"""Worker rows, Worker_Detail data and worker removal against a real PostgreSQL (a throwaway database)."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

import pytest

pytest.importorskip("sqlalchemy")
from sqlalchemy import create_engine, text  # noqa: E402

from server.admin.reader import PostgresPanelReader  # noqa: E402
from server.admin.worker_detail import WorkerDetailService  # noqa: E402
from server.audit import MemoryAuditLog  # noqa: E402
from server.database import sqlalchemy_url, upgrade  # noqa: E402
from server.governance.allocation import MemoryAllocationStore  # noqa: E402
from server.workers.agent_update import AgentUpdateService, PostgresUpdateAttemptStore  # noqa: E402
from server.workers.hub import PostgresWorkerStateStore  # noqa: E402
from server.workers.model_operations import PostgresModelOperationStore  # noqa: E402
from server.workers.registry import PostgresWorkerStore, WorkerRegistry  # noqa: E402
from server.workers.worker_settings import SettingsError, WorkerSettingsService  # noqa: E402

OWNER = "00000000-0000-4000-8000-00000000000a"
HARDWARE = '{"gpus": [{"name": "RTX", "vram_total_gb": 24, "vram_free_gb": 20}], "disk_free_bytes": 1000}'


def seed(engine, now):
    with engine.begin() as conn:
        conn.execute(
            text(
                'INSERT INTO "pleiades"."workers" (id, name, state, token_hash, hardware, owner_user_id, sharing, '
                "agent_version, update_state, pause_started_at, pause_duration_seconds, paused_until, paused_by) VALUES "
                "('w1', 'Box', 'online', 'hash', CAST(:hw AS jsonb), CAST(:o AS uuid), 'private', '1.0', 'outdated', "
                ":start, 3600, :until, 'admin'), "
                "('w2', 'Other', 'online', 'hash2', '{}'::jsonb, NULL, 'shared', NULL, 'current', NULL, NULL, NULL, NULL), "
                "('w3', 'Gone', 'revoked', NULL, '{}'::jsonb, NULL, 'shared', NULL, 'current', NULL, NULL, NULL, NULL)"
            ),
            {"hw": HARDWARE, "o": OWNER, "start": now - timedelta(minutes=30), "until": now + timedelta(minutes=30)},
        )
        conn.execute(text('INSERT INTO "pleiades"."identities" (user_id, email) VALUES (CAST(:u AS uuid), \'ana@example\')'), {"u": OWNER})
        conn.execute(
            text(
                'INSERT INTO "pleiades"."worker_models" (worker_id, model, runtime, loaded, max_concurrency, fit_status) VALUES '
                "('w1', 'm1', 'ollama', true, 2, 'fits'), ('w2', 'm2', 'ollama', false, 1, 'too_large')"
            )
        )
        for index in range(25):
            conn.execute(
                text(
                    'INSERT INTO "pleiades"."jobs" (id, user_id, model, state, worker_id, created_at) VALUES '
                    "(:id, CAST(:u AS uuid), 'm1', 'done', 'w1', :at)"
                ),
                {"id": f"j{index:02d}", "u": OWNER, "at": now - timedelta(minutes=index)},
            )
        conn.execute(
            text('INSERT INTO "pleiades"."jobs" (id, user_id, model, state, worker_id) VALUES (\'other\', CAST(:u AS uuid), \'m2\', \'done\', \'w2\')'),
            {"u": OWNER},
        )
        conn.execute(
            text(
                'INSERT INTO "pleiades"."model_benchmarks" (worker_id, model, runtime, concurrency, tokens_per_second, at) '
                "VALUES ('w1', 'm1', 'ollama', 1, 12, now()), ('w2', 'm2', 'ollama', 1, 5, now())"
            )
        )


def test_the_reader_gives_the_new_columns_one_worker_and_the_jobs_of_that_worker(database_url):
    upgrade(database_url)
    engine = create_engine(sqlalchemy_url(database_url))
    now = datetime.now(timezone.utc)
    seed(engine, now)
    reader = PostgresPanelReader(database_url)
    try:
        everyone = asyncio.run(reader.workers(now - timedelta(days=1)))
        assert [w["id"] for w in everyone] == ["w1", "w2"]
        first = everyone[0]
        assert (first["agent_version"], first["update_state"], first["paused_by"], first["pause_duration_seconds"]) == (
            "1.0", "outdated", "admin", 3600,
        )  # fmt: skip
        assert first["paused_until"] > first["pause_started_at"]
        assert everyone[1]["agent_version"] is None and everyone[1]["paused_until"] is None

        one = asyncio.run(reader.worker("w1", now - timedelta(days=1)))
        assert one is not None and one["id"] == "w1" and [m["model"] for m in one["models"]] == ["m1"]
        assert one["owner_email"] == "ana@example" and "token_hash" not in one
        revoked = asyncio.run(reader.worker("w3", now - timedelta(days=1)))
        assert revoked is not None and revoked["state"] == "revoked"
        assert asyncio.run(reader.worker("ghost", now)) is None

        jobs = asyncio.run(reader.worker_jobs("w1", 20))
        assert len(jobs) == 20 and {j["worker_id"] for j in jobs} == {"w1"}
        assert [j["id"] for j in jobs][:2] == ["j00", "j01"]
        assert [b["worker_id"] for b in asyncio.run(reader.benchmarks(None, "w1"))] == ["w1"]
    finally:
        reader.dispose()
        engine.dispose()


def test_the_detail_service_reads_a_real_database(database_url):
    upgrade(database_url)
    engine = create_engine(sqlalchemy_url(database_url))
    now = datetime.now(timezone.utc)
    seed(engine, now)
    reader = PostgresPanelReader(database_url)

    class Hub:
        def installed_inventory(self, worker_id):
            return {"m1": 10, "extra": 3}

        def is_connected(self, worker_id):
            return True

    updates = AgentUpdateService(PostgresUpdateAttemptStore(database_url), lambda: "2.0")
    service = WorkerDetailService(
        reader, MemoryAllocationStore(), PostgresModelOperationStoreAdapter(database_url), Hub(), updates, clock=lambda: now
    )
    try:
        body = asyncio.run(service.detail("w1"))
        assert body is not None
        assert body["worker"]["owner_email"] == "ana@example" and body["worker"]["use_scope"] == "owner"
        assert body["worker"]["pause"]["paused_by"] == "admin"
        assert 1700 <= body["worker"]["pause"]["remaining_seconds"] <= 1800
        assert body["worker"]["agent"]["update_state"] == "outdated"
        assert body["worker"]["disk_free_bytes"] == 1000
        assert {m["model"]: (m["installed"], m["announced"]) for m in body["models"]} == {
            "m1": (True, True), "extra": (True, False),
        }  # fmt: skip
        assert len(body["jobs"]) == 20 and len(body["measurements"]) == 1
        assert asyncio.run(service.detail("ghost")) is None
    finally:
        reader.dispose()
        engine.dispose()


class PostgresModelOperationStoreAdapter:
    def __init__(self, database_url: str) -> None:
        self.store = PostgresModelOperationStore(database_url)

    async def operations(self, worker_id, limit=50):
        return await self.store.list_for(worker_id, limit)

    async def active_push(self, worker_id):
        return await self.store.active_push(worker_id)


def test_removal_revokes_the_token_keeps_the_history_and_cancels_an_active_push(database_url):
    upgrade(database_url)
    engine = create_engine(sqlalchemy_url(database_url))
    seed(engine, datetime.now(timezone.utc))
    operations = PostgresModelOperationStore(database_url)
    audit = MemoryAuditLog()
    registry = WorkerRegistry(PostgresWorkerStore(database_url))
    states = PostgresWorkerStateStore(database_url)
    cancelled_ids: list[int] = []

    class Pushes:
        async def active_push(self, worker_id):
            return await operations.active_push(worker_id)

        async def cancel(self, worker_id, operation_id, *, actor, origin_ip=""):
            op = await operations.get(operation_id)
            from dataclasses import replace  # noqa: PLC0415

            saved = await operations.save(replace(op, state="cancelled", finished_at=datetime.now(timezone.utc)))
            cancelled_ids.append(operation_id)
            return saved

    async def drop(worker_id):
        return False

    service = WorkerSettingsService(states, Pushes(), registry.revoke, drop, audit=audit)

    async def scenario():
        await operations.begin_push("w1", "qwen3:8b", "admin")
        removal = await service.remove("w1", actor="admin")
        with pytest.raises(SettingsError) as again:
            await service.remove("w1", actor="admin")
        return removal, again.value.code

    try:
        removal, again = asyncio.run(scenario())
        assert removal.cancelled is not None and cancelled_ids == [removal.cancelled.id]
        assert again == "worker_revoked"
        with engine.connect() as conn:
            row = conn.execute(text("SELECT state, token_hash FROM \"pleiades\".\"workers\" WHERE id = 'w1'")).one()
            jobs = conn.execute(text("SELECT count(*) FROM \"pleiades\".\"jobs\" WHERE worker_id = 'w1'")).scalar()
            ops = conn.execute(text("SELECT count(*) FROM \"pleiades\".\"model_operations\" WHERE worker_id = 'w1'")).scalar()
            models = conn.execute(text("SELECT count(*) FROM \"pleiades\".\"worker_models\" WHERE worker_id = 'w1'")).scalar()
        assert (row.state, row.token_hash) == ("revoked", None)
        assert (jobs, ops, models) == (25, 1, 0)
        assert [(e.action, e.result) for e in audit.events] == [("worker.removed", "success"), ("worker.removed", "refused")]
    finally:
        engine.dispose()
