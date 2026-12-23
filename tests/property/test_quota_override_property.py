"""Property 5: a quota override is keyed by user_id with round-trip set/get/delete.

For any user_id and limit map, setting an override and then getting it returns the same limits; setting it twice
keeps exactly one row for that user_id; deleting it makes `get` return None and makes `limits_for` fall back to
the defaults. The same holds through the admin routes, which accept only a canonical UUID in the path.

**Validates: Requirements 2.2, 2.7, 2.8**
"""

from __future__ import annotations

import asyncio

from urllib.parse import quote
import httpx
from fastapi import FastAPI
from hypothesis import given, settings, strategies as st

from server.audit import AuditEvent
from server.errors import install_error_handlers
from server.quotas.admin import build_router
from server.quotas.ledger import UsageLedger
from server.quotas.limits import MemoryOverrideStore, QuotaService

DEFAULTS = {"5h": 100.0, "week": 1000.0, "month": None}
_user_ids = st.uuids().map(str)
_limit = st.one_of(st.none(), st.floats(min_value=0, max_value=1e9, allow_nan=False, allow_infinity=False))
_limits = st.fixed_dictionaries({}, optional={"5h": _limit, "week": _limit, "month": _limit})


def _expected(limits):
    return {w: (None if limits.get(w) is None else float(limits[w])) for w in ("5h", "week", "month")}


def _service(store):
    return QuotaService(UsageLedger.__new__(UsageLedger), store, DEFAULTS)


@settings(max_examples=150, deadline=None)
@given(_user_ids, _limits, _limits)
def test_store_round_trip_keeps_one_row_per_user(user_id, first, second):
    async def scenario():
        store = MemoryOverrideStore()
        service = _service(store)
        await store.set(user_id, first, "admin")
        got_first = await store.get(user_id.upper())
        await store.set(user_id, second, "admin")
        got_second = await store.get(user_id)
        rows = len(store._rows)
        effective = await service.limits_for(user_id)
        removed = await store.delete(user_id)
        return got_first, got_second, rows, effective, removed, await store.get(user_id), await service.limits_for(user_id)

    got_first, got_second, rows, effective, removed, after, fallback = asyncio.run(scenario())
    assert got_first == _expected(first)
    assert got_second == _expected(second) and rows == 1
    assert effective == {w: _expected(second)[w] if _expected(second)[w] is not None else DEFAULTS[w] for w in DEFAULTS}
    assert removed is True and after is None and fallback == DEFAULTS


@settings(max_examples=100, deadline=None)
@given(_user_ids, _limits, st.booleans())
def test_routes_round_trip_and_audit_user_id(user_id, limits, upper):
    async def scenario():
        events: list[AuditEvent] = []
        store = MemoryOverrideStore()
        app = FastAPI()
        install_error_handlers(app)

        async def admin() -> str:
            return "admin"

        async def sink(event: AuditEvent) -> None:
            events.append(event)

        app.include_router(build_router(_service(store), store, admin_dependency=admin, audit=sink))
        path = f"/pleiades/admin/quotas/{user_id.upper() if upper else user_id}"
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as client:
            put = await client.put(path, json={"limits": limits})
            shown = await client.get(path)
            deleted = await client.delete(path)
            shown_after = await client.get(path)
        return events, put, shown, deleted, shown_after

    events, put, shown, deleted, shown_after = asyncio.run(scenario())
    assert put.status_code == 200 and shown.json()["override"] == _expected(limits)
    assert shown.json()["user_id"] == user_id
    assert deleted.status_code == 200 and shown_after.json()["override"] is None
    assert [e.action for e in events] == ["quota.override_set", "quota.override_deleted"]
    assert all(e.actor == "admin" and e.target == user_id for e in events)
    assert events[0].details["limit_5h"] == _expected(limits)["5h"]


@settings(max_examples=100, deadline=None)
@given(
    st.one_of(
        st.emails(),
        st.uuids().map(lambda u: u.hex),
        st.uuids().map(lambda u: f"urn:uuid:{u}"),
        st.uuids().map(lambda u: f"{{{u}}}"),
        st.text(alphabet="abcxyz-.@", min_size=1, max_size=40),
    )
)
def test_a_path_value_that_is_not_a_canonical_uuid_is_refused(raw):
    # O valor vai como um único segmento percent-encoded. Sem isso, "/" cria outro segmento e "#" vira fragmento
    # (descartado pelo cliente), e o roteador responde 307 de barra final para um caminho que também é recusado.
    segment = quote(raw, safe="")
    async def scenario():
        store = MemoryOverrideStore()
        app = FastAPI()
        install_error_handlers(app)

        async def admin() -> str:
            return "admin"

        app.include_router(build_router(_service(store), store, admin_dependency=admin))
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://t") as client:
            return await client.put(f"/pleiades/admin/quotas/{segment}", json={"limits": {"5h": 1}}), len(store._rows)

    response, rows = asyncio.run(scenario())
    assert response.status_code in (400, 404, 405, 422) and rows == 0
    if response.status_code == 400:
        assert response.json()["error"] == "invalid_request"
