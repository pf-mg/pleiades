"""Quota limits, overrides and GET /v1/pleiades/quota."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import httpx
import pytest
from starlette.applications import Starlette

from server.auth.key_status import AuthError
from server.quotas.ledger import MemoryUsageStore, UsageLedger, UsageRecord
from server.quotas.limits import (
    MemoryOverrideStore,
    QuotaRouteMiddleware,
    QuotaService,
    default_limits,
)

SAO_PAULO = ZoneInfo("America/Sao_Paulo")
NOW = datetime(2030, 5, 15, 15, 0, tzinfo=timezone.utc)


def run(coro):
    return asyncio.run(coro)


def usage(user_id, at, tokens=100):
    return UsageRecord(
        user_id=user_id, email=f"{user_id}@example.test", model="m", requested_model="m", input_tokens=tokens, output_tokens=0, weight=1.0, at=at
    )


def make_service(defaults=None, store=None):
    store = store or MemoryUsageStore()
    return QuotaService(UsageLedger(store, SAO_PAULO), MemoryOverrideStore(), defaults, lambda: NOW), store


def test_default_limits_come_from_the_environment():
    env = {"PLEIADES_QUOTA_5H_TOKENS": "1000", "PLEIADES_QUOTA_MONTH_TOKENS": " 50000.5 ", "PLEIADES_QUOTA_WEEK_TOKENS": ""}
    assert default_limits(env) == {"5h": 1000.0, "week": None, "month": 50000.5}
    assert default_limits({}) == {"5h": None, "week": None, "month": None}


@pytest.mark.parametrize("raw", ["abc", "-1", "nan", "inf"])
def test_invalid_default_limit_is_refused(raw):
    with pytest.raises(ValueError):
        default_limits({"PLEIADES_QUOTA_WEEK_TOKENS": raw})


def test_override_replaces_only_the_windows_it_sets():
    service, _ = make_service({"5h": 100.0, "week": 500.0, "month": None})

    async def scenario():
        before = await service.limits_for("User-Ana")
        await service._overrides.set("user-ana", {"5h": 10.0, "week": None, "month": 900.0}, "admin")
        return before, await service.limits_for("USER-ANA"), await service.limits_for("user-bob")

    before, ana, bob = run(scenario())
    assert before == bob == {"5h": 100.0, "week": 500.0, "month": None}
    assert ana == {"5h": 10.0, "week": 500.0, "month": 900.0}


def test_override_can_be_removed_and_refuses_bad_values():
    store = MemoryOverrideStore()

    async def scenario():
        await store.set("user-a", {"5h": 1.0}, "admin")
        assert await store.get("user-a") == {"5h": 1.0, "week": None, "month": None}
        assert await store.delete("user-a") is True
        assert await store.delete("user-a") is False
        return await store.get("user-a")

    assert run(scenario()) is None
    for bad in ({"5h": -1.0}, {"day": 1.0}, {"week": float("nan")}):
        with pytest.raises(ValueError):
            run(store.set("user-a", bad, "admin"))


def test_status_joins_usage_and_limits_by_window():
    service, store = make_service({"5h": 150.0, "week": 1000.0, "month": None})

    async def scenario():
        await store.insert(usage("user-ana", NOW - timedelta(hours=1)))
        await store.insert(usage("user-ana", NOW - timedelta(hours=1), tokens=100))
        await store.insert(usage("user-ana", NOW - timedelta(days=1)))
        return await service.response("user-ana")

    body = run(scenario())
    assert body["user_id"] == "user-ana" and body["email"] is None and body["unit"] == "weighted_tokens"
    assert body["timezone"] == "America/Sao_Paulo"
    five, week, month = (body["windows"][w] for w in ("5h", "week", "month"))
    assert (five["used"], five["limit"], five["remaining"], five["exceeded"]) == (200.0, 150.0, 0.0, True)
    assert (week["used"], week["limit"], week["remaining"], week["exceeded"]) == (300.0, 1000.0, 700.0, False)
    assert (month["limit"], month["remaining"], month["exceeded"]) == (None, None, False)
    assert five["window_start"] == "2030-05-15T10:00:00Z"
    assert week["window_start"] == "2030-05-13T03:00:00Z"


def make_app(service, outcome):
    async def authenticate(request, key):
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    app = Starlette()
    app.add_middleware(QuotaRouteMiddleware, quota=service, authenticate=authenticate)
    return app


class Token:
    def __init__(self, user_id, email=None):
        self.user_email = email
        self.user_id = user_id


async def get(app, path="/v1/pleiades/quota"):
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as client:
        return await client.get(path, headers={"authorization": "Bearer k"})


def test_route_answers_for_the_caller_only():
    service, store = make_service({"5h": 500.0, "week": None, "month": None})
    run(store.insert(usage("user-ana", NOW - timedelta(hours=1))))
    run(store.insert(usage("user-bob", NOW - timedelta(hours=1), tokens=7)))
    response = run(get(make_app(service, Token("user-ana"))))
    assert response.status_code == 200
    assert response.headers["cache-control"] == "no-store"
    assert response.json()["windows"]["5h"]["used"] == 100.0


def test_route_maps_authentication_errors_and_ignores_other_paths():
    service, _ = make_service()
    denied = run(get(make_app(service, AuthError("invalid_token"))))
    assert denied.status_code == 401 and denied.json()["error"] == "invalid_token"
    anonymous = run(get(make_app(service, Token(""))))
    assert anonymous.status_code == 401
    other = run(get(make_app(service, Token("user-ana")), "/other"))
    assert other.status_code == 404


def test_route_hides_internal_errors():
    service, _ = make_service()
    response = run(get(make_app(service, RuntimeError("secret detail"))))
    assert response.status_code == 500
    assert "secret" not in response.text
