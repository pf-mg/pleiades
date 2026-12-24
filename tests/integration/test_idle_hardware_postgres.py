"""Idle hardware and queue priority against a real PostgreSQL (a throwaway database)."""

from __future__ import annotations

import asyncio
import json

import pytest

sqlalchemy = pytest.importorskip("sqlalchemy")
from sqlalchemy import create_engine, text  # noqa: E402

from server.database import sqlalchemy_url, upgrade  # noqa: E402
from server.quotas.admission import LOW, NORMAL, REJECT, AdmissionService  # noqa: E402
from server.quotas.ledger import PostgresUsageStore, UsageLedger, UsageRecord  # noqa: E402
from server.quotas.limits import MemoryOverrideStore, QuotaService  # noqa: E402
from server.quotas.reservations import PostgresReservationStore  # noqa: E402
from server.scheduler.queue import LOW_PRIORITY, PostgresJobQueue  # noqa: E402
from server.workers.registry import PostgresWorkerStore, WorkerRegistry  # noqa: E402

OVER = "5a1f3c2e-9b44-4d6a-8e07-1c2d3e4f5a6b"
INSIDE = "c3d4e5f6-0a1b-4c2d-8e3f-4a5b6c7d8e9f"
SECURITY = json.dumps({"runtimes": {"ollama": {"ok": True}}})


@pytest.fixture()
def env(database_url):
    upgrade(database_url)
    engine = create_engine(sqlalchemy_url(database_url))
    queue = PostgresJobQueue(database_url, lease_seconds=30)
    registry = WorkerRegistry(PostgresWorkerStore(database_url))
    registration = asyncio.run(registry.register(asyncio.run(registry.create_code("admin")).code, "w1"))
    with engine.begin() as conn:
        conn.execute(
            text('UPDATE "pleiades"."workers" SET state = \'online\', security = CAST(:s AS jsonb), mode = \'strict\' WHERE id = :id'),
            {"s": SECURITY, "id": registration.worker.id},
        )
        conn.execute(
            text(
                'INSERT INTO "pleiades"."worker_models" (worker_id, model, runtime, max_concurrency, fit_status) '
                "VALUES (:id, 'model-a', 'ollama', 1, 'fits')"
            ),
            {"id": registration.worker.id},
        )
    yield queue, registration.worker.id, database_url
    queue.dispose()
    engine.dispose()


def test_hardware_is_idle_only_with_a_free_slot_and_no_inside_quota_job_waiting(env):
    queue, worker_id, _ = env

    async def scenario():
        results = [await queue.idle_hardware("model-a", {worker_id: 2})]
        results.append(await queue.idle_hardware("model-a", {worker_id: 0}))
        results.append(await queue.idle_hardware("model-b", {worker_id: 2}))
        results.append(await queue.idle_hardware("auto", {worker_id: 2}))
        await queue.enqueue("low", OVER, "model-a", priority=LOW_PRIORITY)
        results.append(await queue.idle_hardware("model-a", {worker_id: 2}))
        await queue.enqueue("normal", INSIDE, "model-a", priority=0)
        results.append(await queue.idle_hardware("model-a", {worker_id: 2}))
        await queue.cancel("normal")
        await queue.cancel("low")
        job = await queue.claim_next(worker_id, 2)
        results.append(job)
        await queue.enqueue("busy", "0d0d0d0d-0000-4000-8000-000000000004", "model-a")
        claimed = await queue.claim_next(worker_id, 2)
        results.append(await queue.idle_hardware("model-a", {worker_id: 2}))
        return results, claimed

    results, claimed = asyncio.run(scenario())
    assert results == [True, False, False, True, True, False, None, False]
    assert claimed is not None and claimed.id == "busy"


def test_an_inside_quota_job_is_delivered_before_an_older_over_quota_job(env):
    queue, worker_id, _ = env

    async def scenario():
        await queue.enqueue("over", OVER, "model-a", priority=LOW_PRIORITY)
        await queue.enqueue("inside", INSIDE, "model-a", priority=0)
        return (await queue.claim_next(worker_id, 2)).id

    assert asyncio.run(scenario()) == "inside"


def test_admission_with_the_real_ledger_and_queue(env):
    queue, worker_id, database_url = env
    ledger = UsageLedger(PostgresUsageStore(database_url))
    quota = QuotaService(ledger, MemoryOverrideStore(), {"5h": 100.0, "week": None, "month": None})

    async def idle(model):
        return await queue.idle_hardware(model, {worker_id: 2})

    service = AdmissionService(quota, ledger, idle, PostgresReservationStore(database_url))

    async def scenario():
        from datetime import datetime, timezone

        now = datetime.now(timezone.utc)
        await ledger.record(UsageRecord(OVER, "over@example", "model-a", "model-a", 200, 0, 1.0, now))
        first = await service.decide(OVER, "model-a")
        await queue.enqueue("normal", INSIDE, "model-a", priority=0)
        second = await service.decide(OVER, "model-a")
        third = await service.decide(INSIDE, "model-a")
        return first, second, third

    first, second, third = asyncio.run(scenario())
    assert first.kind == LOW
    assert second.kind == REJECT and 60 <= second.retry_after <= 5 * 3600
    assert third.kind == NORMAL


def test_parallel_admissions_of_one_user_are_bounded_by_the_reservation(env):
    queue, worker_id, database_url = env
    ledger = UsageLedger(PostgresUsageStore(database_url))
    quota = QuotaService(ledger, MemoryOverrideStore(), {"5h": 100.0, "week": None, "month": None})
    store = PostgresReservationStore(database_url)

    async def busy(model):
        return False

    service = AdmissionService(quota, ledger, busy, store, in_flight_cap=3)

    async def scenario():
        return await asyncio.gather(*(service.decide(INSIDE, "model-a", token_estimate=100) for _ in range(6)))

    results = asyncio.run(scenario())
    kinds = sorted(r.kind for r in results)
    # One request fits (held 0 < 100). After it the held total reaches the limit, so the others are over quota
    # (rejected: no idle hardware) or at the in-flight cap. Only the admitted one holds a reservation.
    assert kinds.count(NORMAL) == 1
    assert sum(r.reservation_id is not None for r in results) == 1
    assert all(r.retry_after is not None and r.retry_after >= 5 for r in results if r.kind != NORMAL)
    store.dispose()
