"""The audit log: append-only table, clean details, quota admin route and discarded results."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from fastapi import FastAPI

from server.audit import AuditEvent, MemoryAuditLog, clean_details
from server.errors import install_error_handlers
from server.provider.broker import JobBroker, _Live
from server.quotas.admin import build_router
from server.quotas.ledger import UsageLedger
from server.quotas.limits import MemoryOverrideStore, QuotaService
from server.workers import protocol as proto
from server.workers.protocol import JobEvent

# --- details never keep secrets or content ----------------------------------------------


def test_clean_details_hides_secrets_and_content():
    fake_key = "sk-" + "a1b2c3d4e5f6g7h8"
    details = clean_details(
        {
            "api_key": "anything",
            "prompt": "tell me a secret",
            "note": f"used {fake_key} once",
            "models": 3,
            "nested": {"token": "x", "ok": True},
            "long": "x" * 2000,
        }
    )
    text = str(details)
    assert details["api_key"] == "[REDACTED]" and details["prompt"] == "[REDACTED]"
    assert fake_key not in text and "tell me a secret" not in text
    assert details["models"] == 3 and details["nested"]["ok"] is True
    assert len(details["long"]) < 600


def test_memory_log_keeps_clean_events():
    async def scenario():
        log = MemoryAuditLog()
        await log(AuditEvent("a", "x.y", "t", "", details={"password": "p", "n": 1}))
        return log.events

    (event,) = asyncio.run(scenario())
    assert event.details == {"password": "[REDACTED]", "n": 1}


# --- the database refuses to change or remove a row -------------------------------------


def test_the_database_accepts_only_inserts(database_url):
    pytest.importorskip("sqlalchemy")
    from sqlalchemy import create_engine, text

    from server.audit import PostgresAuditLog
    from server.database import sqlalchemy_url, upgrade

    upgrade(database_url)
    log = PostgresAuditLog(database_url)
    engine = create_engine(sqlalchemy_url(database_url))
    now = datetime.now(timezone.utc)

    async def write():
        await log.record(AuditEvent("ana", "model.state_changed", "m1", "192.0.2.10", details={"state": "active"}))
        await log.record(
            AuditEvent("bia", "quota.override_set", "user", "192.0.2.11", "success", {"api_key": "hidden", "n": 2})
        )
        await log.record(AuditEvent("ana", "ip_allowlist.add", "192.0.2.0/24", "192.0.2.10"))
        return (
            await log.query(),
            await log.query(actor="ana"),
            await log.query(action="quota.override_set"),
            await log.query(since=now + timedelta(hours=1)),
            await log.query(until=now + timedelta(hours=1), actor="ana", action="ip_allowlist.add"),
        )

    everything, by_actor, by_action, future, combined = asyncio.run(write())
    assert len(everything) == 3 and everything[0].action == "ip_allowlist.add"
    assert {r.action for r in by_actor} == {"model.state_changed", "ip_allowlist.add"}
    assert [r.actor for r in by_action] == ["bia"]
    assert by_action[0].details == {"api_key": "[REDACTED]", "n": 2}
    assert by_action[0].origin_ip == "192.0.2.11" and by_action[0].result == "success"
    assert future == [] and len(combined) == 1

    for statement in (
        "UPDATE \"pleiades\".\"audit_log\" SET result = 'failure'",
        'DELETE FROM "pleiades"."audit_log"',
        'TRUNCATE "pleiades"."audit_log"',
    ):
        with pytest.raises(Exception, match="append-only"):
            with engine.begin() as conn:
                conn.execute(text(statement))
    with engine.connect() as conn:
        assert conn.execute(text('SELECT count(*) FROM "pleiades"."audit_log"')).scalar() == 3
    engine.dispose()


# --- the quota admin route --------------------------------------------------------------


ANA = "0b0c9a52-3f0e-4a57-9d3e-5f5a1c1d2e3f"


def _quota_app(events, overrides):
    app = FastAPI()
    install_error_handlers(app)
    service = QuotaService(UsageLedger.__new__(UsageLedger), overrides, {"5h": 100.0, "week": None, "month": None})

    async def admin() -> str:
        return "admin"

    async def sink(event: AuditEvent) -> None:
        events.append(event)

    app.include_router(build_router(service, overrides, admin_dependency=admin, audit=sink))
    return app


def test_quota_override_routes_store_and_audit_each_change():
    async def scenario():
        events: list[AuditEvent] = []
        overrides = MemoryOverrideStore()
        app = _quota_app(events, overrides)
        client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app, client=("192.0.2.5", 1)), base_url="http://t")
        base = "/pleiades/admin/quotas"
        async with client:
            put = await client.put(f"{base}/{ANA.upper()}", json={"limits": {"5h": 500, "month": 9000}})
            shown = await client.get(f"{base}/{ANA}")
            bad = await client.put(f"{base}/{ANA}", json={"limits": {"year": 1}})
            negative = await client.put(f"{base}/{ANA}", json={"limits": {"5h": -1}})
            gone = await client.delete(f"{base}/{ANA}")
            missing = await client.delete(f"{base}/{ANA}")
            invalid = await client.get(f"{base}/ana@example")
        return events, put, shown, bad, negative, gone, missing, invalid

    events, put, shown, bad, negative, gone, missing, invalid = asyncio.run(scenario())
    assert put.status_code == 200 and put.json()["effective"] == {"5h": 500.0, "week": None, "month": 9000.0}
    assert shown.json()["override"] == {"5h": 500.0, "week": None, "month": 9000.0}
    assert shown.json()["defaults"]["5h"] == 100.0
    assert bad.status_code == 400 and negative.status_code == 400
    assert gone.status_code == 200 and gone.json()["effective"]["5h"] == 100.0
    assert missing.status_code == 404
    assert invalid.status_code == 400 and invalid.json()["error"] == "invalid_request"
    assert [e.action for e in events] == ["quota.override_set", "quota.override_deleted"]
    assert events[0].actor == "admin" and events[0].target == ANA and events[0].origin_ip == "192.0.2.5"
    assert events[0].details["limit_5h"] == 500.0


# --- the result of a discarded job ------------------------------------------------------


class _Hub:
    def add_job_listener(self, listener) -> None:
        pass


class _Queue:
    lease_seconds = 30.0

    def __init__(self, completes: bool) -> None:
        self.completes = completes

    async def complete(self, job_id, worker_id, finish_reason, usage) -> bool:
        return self.completes


def _done(job_id: str) -> JobEvent:
    data = {"finish_reason": "stop", "usage": {"prompt_tokens": 1, "completion_tokens": 1}}
    return JobEvent(proto.DONE, "w1", job_id, data)


def test_a_result_for_a_job_nobody_waits_for_is_audited():
    async def scenario():
        events: list[AuditEvent] = []

        async def sink(event: AuditEvent) -> None:
            events.append(event)

        broker = JobBroker(_Queue(True), _Hub(), audit=sink)
        await broker._on_event(_done("job-unknown"))  # nobody waits for this job
        await broker._on_event(JobEvent(proto.CHUNK, "w1", "job-unknown", {"seq": 0, "delta": "x", "reasoning_delta": ""}))
        live = _Live("job-1")
        live.worker_id = "w2"
        broker._live["job-1"] = live
        await broker._on_event(_done("job-1"))  # the job went to another worker
        broker._queue = _Queue(False)
        live.worker_id = "w1"
        await broker._on_event(_done("job-1"))  # the job is no longer running
        return events

    events = asyncio.run(scenario())
    assert [e.action for e in events] == ["job.result_discarded"] * 3
    assert [e.details["reason"] for e in events] == ["job_not_assigned", "job_not_assigned", "job_not_running"]
    assert events[0].actor == "w1" and events[0].target == "job-unknown" and events[0].result == "discarded"
