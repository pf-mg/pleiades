"""GET /pleiades/admin/quotas/{user_id}: identity, key metadata, windows, in-flight, duplicates, audit, unknown, 404."""
from __future__ import annotations

from datetime import datetime, timezone
from types import SimpleNamespace

from fastapi import FastAPI
from fastapi.testclient import TestClient

from server.admin.user_detail import AUDIT_ACTIONS, AUDIT_LIMIT, user_detail
from server.errors import install_error_handlers
from server.identity.aliasing import duplicate_groups
from server.quotas.admin import build_router
from server.quotas.ledger import MemoryUsageStore, UsageLedger
from server.quotas.limits import MemoryOverrideStore, QuotaService

ANA = "11111111-1111-4111-8111-111111111111"
ANA2 = "33333333-3333-4333-8333-333333333333"
BOB = "22222222-2222-4222-8222-222222222222"
GHOST = "44444444-4444-4444-8444-444444444444"
NOW = datetime(2030, 1, 2, 12, 0, tzinfo=timezone.utc)


class DetailReader:
    def __init__(self):
        self.filters = []

    async def identities_page(self, f, now=None):
        self.filters.append(f)
        if f.user_id == ANA:
            return [{"user_id": ANA, "email": "ana@example", "name": "Ana", "first_seen_at": None, "last_seen_at": None,
                     "used": {"5h": 1500.0, "week": 10.0, "month": 10.0}, "override": None}], 1
        if f.user_id == BOB:  # usage and no identity record
            return [{"user_id": BOB, "email": None, "name": None, "first_seen_at": None, "last_seen_at": None,
                     "used": {"5h": 5.0, "week": 6.0, "month": 7.0}, "override": None}], 1
        return [], 0

    async def identity_detail(self, user_id):
        if user_id != ANA:
            return None
        return {"user_id": ANA, "email": "ana@example", "name": "Ana", "first_seen_at": "2030-01-01T00:00:00Z",
                "last_seen_at": "2030-01-02T00:00:00Z",
                "key": {"exists": True, "created_at": "2030-01-01T00:00:00Z", "expires_at": None, "last_used_at": None}}

    async def in_flight(self, user_id, now=None):
        return {"count": 2, "weighted_tokens": 40.0}

    async def alias_groups(self):
        return {ANA: [{"user_id": ANA2, "email": "ana+x@example"}]}


class AuditLog:
    def __init__(self):
        self.calls = []

    async def query(self, **kwargs):
        self.calls.append(kwargs)
        return [SimpleNamespace(id=1, at=NOW, actor="admin@example", action="quota.override_set", target=ANA,
                                origin_ip="198.51.100.1", result="success", details={"limit_5h": 10})]


def make_client(with_detail=True):
    reader, log = DetailReader(), AuditLog()
    quota = QuotaService(UsageLedger(MemoryUsageStore()), MemoryOverrideStore(), {"5h": 1000, "week": None, "month": None})

    async def detail(user_id):
        return await user_detail(user_id, reader=reader, defaults=quota.defaults, zone=quota.zone, audit_log=log, now=NOW)

    app = FastAPI()
    app.include_router(build_router(quota, MemoryOverrideStore(), admin_dependency=lambda: "admin@example",
                                    detail=detail if with_detail else None))
    install_error_handlers(app)
    return TestClient(app), reader, log


def test_a_known_user_has_identity_key_windows_in_flight_duplicates_and_the_latest_audit_events():
    client, reader, log = make_client()
    body = client.get(f"/pleiades/admin/quotas/{ANA}").json()
    assert body["known"] is True
    assert body["identity"]["email"] == "ana@example"
    assert body["key"]["exists"] is True and body["key"]["last_used_at"] is None
    assert body["windows"]["5h"]["used"] == 1500.0 and body["windows"]["5h"]["exceeded"] is True
    assert body["windows"]["week"]["limit"] is None and body["windows"]["week"]["exceeded"] is False
    assert body["limits"]["5h"] == 1000 and body["defaults"]["5h"] == 1000
    assert body["in_flight"] == {"count": 2, "weighted_tokens": 40.0}
    assert body["duplicates"] == [{"user_id": ANA2, "email": "ana+x@example"}]
    assert [r["action"] for r in body["audit"]["records"]] == ["quota.override_set"]
    assert log.calls == [{"target": ANA, "actions": AUDIT_ACTIONS, "limit": AUDIT_LIMIT}] and AUDIT_LIMIT == 20


def test_a_user_with_usage_and_no_identity_record_is_unknown_not_an_error():
    client, _, _ = make_client()
    response = client.get(f"/pleiades/admin/quotas/{BOB}")
    assert response.status_code == 200
    body = response.json()
    assert body["known"] is False and body["identity"] is None and body["key"] is None
    assert body["windows"]["month"]["used"] == 7.0 and body["duplicates"] == []


def test_a_user_the_gateway_knows_nothing_about_is_a_404_not_found():
    client, _, _ = make_client()
    response = client.get(f"/pleiades/admin/quotas/{GHOST}")
    assert response.status_code == 404
    assert response.json()["error"] == "not_found"


def test_a_malformed_user_id_is_still_a_400_and_without_a_detail_source_the_old_answer_is_kept():
    client, _, _ = make_client()
    assert client.get("/pleiades/admin/quotas/ana@example").status_code == 400
    plain, _, _ = make_client(with_detail=False)
    body = plain.get(f"/pleiades/admin/quotas/{GHOST}").json()
    assert set(body) == {"user_id", "override", "defaults", "effective"}


def test_duplicate_groups_pair_users_with_the_same_alias_key_only():
    rows = [(ANA, "Ana@Example"), (ANA2, "ana+tag@example"), (BOB, "bob@example"), (GHOST, "")]
    groups = duplicate_groups(rows)
    assert groups == {
        ANA: [{"user_id": ANA2, "email": "ana+tag@example"}],
        ANA2: [{"user_id": ANA, "email": "Ana@Example"}],
    }
