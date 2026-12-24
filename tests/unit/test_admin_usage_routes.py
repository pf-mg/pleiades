"""Usage routes of the Quotas page: day-range validation, admin-only access, no request content, export audit."""

from __future__ import annotations

import csv
import io
from datetime import date, datetime, timezone

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from server.admin.routes import build_router
from server.admin import usage_query as uq
from server.app import ADMIN, CLIENT, WORKER, allowed_on, route_class
from server.errors import install_error_handlers
from server.quotas.ledger import MemoryUsageStore, UsageLedger
from server.quotas.limits import MemoryOverrideStore, QuotaService

ANA = "11111111-1111-4111-8111-111111111111"
BOB = "22222222-2222-4222-8222-222222222222"
USAGE_PATHS = ("summary", "series", "by-model", "top", "export")
FORBIDDEN_KEYS = {"payload", "prompt", "messages", "content", "api_key", "key", "token", "token_hash", "authorization"}


class UsageReader:
    """The reader methods the usage routes call, with canned rows. It records each filter it receives."""

    def __init__(self):
        self.calls = []

    async def workers(self, since):
        return []

    async def local_usage(self, since):
        return []

    async def alias_groups(self):
        return {}

    async def identities_page(self, f, now=None):
        self.calls.append(("page", f))
        rows = [
            {"user_id": ANA, "email": "ana@example", "name": "Ana", "first_seen_at": None, "last_seen_at": None,
             "used": {"5h": 1500.0, "week": 10.0, "month": 10.0}, "override": None},
            {"user_id": BOB, "email": None, "name": None, "first_seen_at": None, "last_seen_at": None,
             "used": {"5h": 5.0, "week": 6.0, "month": 7.0}, "override": {"5h": 50.0, "week": None, "month": 100.0}},
        ]
        return rows, 42

    async def usage_summary(self, f, now=None):
        self.calls.append(("summary", f))
        return {"requests": 1, "input_tokens": 2, "output_tokens": 3, "real_tokens": 5, "weighted_tokens": 6.0, "active_users": 1}

    async def usage_series(self, f, now=None):
        self.calls.append(("series", f))
        return [{"day": "2030-01-02", "requests": 1, "input_tokens": 2, "output_tokens": 3, "weighted_tokens": 4.0, "active_users": 1}]

    async def usage_by_model(self, f, now=None):
        self.calls.append(("by-model", f))
        return [{"model": "m1", "requests": 1, "input_tokens": 2, "output_tokens": 3, "weighted_tokens": 4.0}]

    async def usage_top(self, f, limit=10, now=None):
        self.calls.append(("top", f, limit))
        return [{"user_id": ANA, "email": "ana@example", "name": "Ana", "requests": 1, "input_tokens": 2, "output_tokens": 3, "weighted_tokens": 4.0}]

    async def usage_export(self, f, now=None):
        self.calls.append(("export", f))
        return [
            {"user_id": ANA, "email": "=HYPERLINK(\"http://x\",\"a,b\")", "day": date(2030, 1, 2), "model": "m,1", "requests": 1,
             "input_tokens": 2, "output_tokens": 3, "weighted_tokens": 4.5},
            {"user_id": BOB, "email": None, "day": date(2030, 1, 3), "model": "m2", "requests": 2,
             "input_tokens": 4, "output_tokens": 6, "weighted_tokens": 8.0},
        ]


def make_client(admin=lambda: "admin@example", audit=None):
    reader, events = UsageReader(), []

    async def record(event):
        events.append(event)

    audit = audit or record

    quota = QuotaService(UsageLedger(MemoryUsageStore()), MemoryOverrideStore(), {"5h": 1000, "week": None, "month": None})
    app = FastAPI()
    app.include_router(build_router(reader=reader, quota=quota, audit_sink=audit, admin_dependency=admin))
    install_error_handlers(app)
    return TestClient(app), reader, events


def _walk(value):
    if isinstance(value, dict):
        for key, item in value.items():
            yield key
            yield from _walk(item)
    elif isinstance(value, list):
        for item in value:
            yield from _walk(item)


@pytest.mark.parametrize("path", USAGE_PATHS)
@pytest.mark.parametrize("days", ["0", "91", "-1", "abc", "", "7.5"])
def test_days_outside_one_to_ninety_is_a_400_invalid_request(path, days):
    client, reader, events = make_client()
    response = client.get(f"/pleiades/admin/usage/{path}?days={days}")
    assert response.status_code == 400
    assert response.json()["error"] == "invalid_request"
    assert reader.calls == [] and events == []


@pytest.mark.parametrize("path", USAGE_PATHS)
def test_days_one_and_ninety_are_accepted_and_reach_the_reader(path):
    client, reader, _ = make_client()
    for days in (1, 90):
        assert client.get(f"/pleiades/admin/usage/{path}?days={days}").status_code == 200
    assert [c[1].days for c in reader.calls] == [1, 90]


@pytest.mark.parametrize("path", USAGE_PATHS)
def test_a_user_id_that_is_not_a_uuid_is_a_400_and_a_valid_one_is_passed_on_in_canonical_form(path):
    client, reader, _ = make_client()
    assert client.get(f"/pleiades/admin/usage/{path}?user_id=ana@example").status_code == 400
    assert client.get(f"/pleiades/admin/usage/{path}?user_id={ANA.upper()}").status_code == 200
    assert reader.calls[-1][1].user_id == ANA


def test_the_list_validates_sort_order_and_page_size_and_passes_the_filter_on():
    client, reader, _ = make_client()
    for query in ("sort=password", "order=sideways", "page=0", "page_size=0", "page_size=101"):
        assert client.get(f"/pleiades/admin/quotas?{query}").status_code == 400, query
    assert reader.calls == []
    body = client.get("/pleiades/admin/quotas?search=ana&sort=used_week&order=desc&page=3&page_size=100").json()
    f = reader.calls[-1][1]
    assert (f.search, f.sort, f.order, f.page, f.page_size) == ("ana", "used_week", "desc", 3, 100)
    assert (body["total"], body["page"], body["page_size"]) == (42, 3, 100)
    client.get("/pleiades/admin/quotas")
    assert reader.calls[-1][1].page_size == 25


def test_the_list_joins_the_override_and_the_default_limits_and_marks_the_exceeded_window():
    client, *_ = make_client()
    ana, bob = client.get("/pleiades/admin/quotas").json()["users"]
    assert ana["limits"] == {"5h": 1000, "week": None, "month": None}
    assert ana["windows"]["5h"]["exceeded"] is True and ana["windows"]["week"]["exceeded"] is False
    assert bob["limits"] == {"5h": 50.0, "week": None, "month": 100.0} and bob["override"]["5h"] == 50.0
    assert bob["windows"]["5h"]["remaining"] == 45.0 and bob["email"] is None


@pytest.mark.parametrize("path", [f"usage/{p}" for p in USAGE_PATHS] + ["quotas"])
def test_a_caller_that_is_not_an_administrator_gets_403_and_nothing_is_read(path):
    def deny():
        raise HTTPException(403, detail={"code": "forbidden", "message": "no"})

    client, reader, events = make_client(admin=deny)
    assert client.get(f"/pleiades/admin/{path}").status_code == 403
    assert reader.calls == [] and events == []


@pytest.mark.parametrize(
    "path", ["/pleiades/admin/quotas", f"/pleiades/admin/quotas/{ANA}"] + [f"/pleiades/admin/usage/{p}" for p in USAGE_PATHS]
)
@pytest.mark.parametrize("method", ["GET", "PUT", "DELETE"])
def test_the_routes_belong_to_the_admin_listener_only(path, method):
    assert route_class(path, method) == ADMIN
    assert allowed_on("admin", ADMIN)
    assert not allowed_on("client", ADMIN) and not allowed_on("worker", ADMIN)
    assert route_class(path, method) not in (CLIENT, WORKER)


def test_no_response_and_no_query_carries_request_content_or_a_key():
    client, reader, _ = make_client()
    for path in ["quotas"] + [f"usage/{p}" for p in USAGE_PATHS if p != "export"]:
        body = client.get(f"/pleiades/admin/{path}").json()
        assert not (set(_walk(body)) & FORBIDDEN_KEYS), path
    now = datetime(2030, 1, 2, tzinfo=timezone.utc)
    from zoneinfo import ZoneInfo

    f, zone = uq.UsageFilter(search="a", user_id=ANA), ZoneInfo("America/Sao_Paulo")
    queries = [
        uq.build_list_query(f, now, zone), uq.build_series_query(f, now, zone), uq.build_by_model_query(f, now, zone),
        uq.build_top_query(f, now, zone), uq.build_summary_query(f, now, zone), uq.build_export_query(f, now, zone),
    ]
    for query in queries:
        sql = query.sql.lower()
        assert not any(word in sql for word in ("payload", "messages", "prompt", "token_hash", "api_key", '"jobs"'))
        # User input only travels as a bound parameter.
        assert ANA not in query.sql and "'a'" not in query.sql


def test_export_is_csv_with_the_contract_columns_escaped_and_audited():
    client, reader, events = make_client()
    response = client.get("/pleiades/admin/usage/export?days=30&search=ana&sort=name&order=desc")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/csv")
    assert "attachment" in response.headers["content-disposition"]
    rows = list(csv.reader(io.StringIO(response.text, newline="")))
    assert rows[0] == ["user_id", "email", "day", "model", "requests", "input_tokens", "output_tokens", "weighted_tokens"]
    assert rows[1] == [ANA, "'=HYPERLINK(\"http://x\",\"a,b\")", "2030-01-02", "m,1", "1", "2", "3", "4.5"]
    assert rows[2] == [BOB, "", "2030-01-03", "m2", "2", "4", "6", "8"]
    f = reader.calls[-1][1]
    assert (f.days, f.search, f.sort, f.order) == (30, "ana", "name", "desc")

    (event,) = events
    assert (event.actor, event.action, event.target, event.result) == ("admin@example", "usage.export", "all", "success")
    assert event.details["days"] == 30 and event.details["search"] == "ana" and event.details["rows"] == 2
    assert not (set(event.details) & FORBIDDEN_KEYS)


def test_each_export_is_audited_with_its_user_filter():
    client, _, events = make_client()
    client.get(f"/pleiades/admin/usage/export?days=7&user_id={BOB}")
    client.get("/pleiades/admin/usage/export")
    assert [(e.action, e.target, e.details["days"]) for e in events] == [("usage.export", BOB, 7), ("usage.export", "all", 7)]
    assert events[0].details["user_id"] == BOB


def test_an_export_whose_audit_write_fails_is_not_delivered():
    async def broken(event):
        raise RuntimeError("audit down")

    client, _, _ = make_client(audit=broken)
    with pytest.raises(RuntimeError):
        client.get("/pleiades/admin/usage/export")
