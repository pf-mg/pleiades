"""``PostgresModelOperationStore``, the Agent_Version columns of the worker store and the push service on a real
PostgreSQL (a throwaway database) (spec worker-model-push-and-panel, Requirements 1.1-1.3, 2.10, 4.7-4.13).
"""
from __future__ import annotations

import asyncio
from dataclasses import replace
from datetime import datetime, timedelta, timezone

import httpx
import pytest

pytest.importorskip("sqlalchemy")

from sqlalchemy import create_engine, text  # noqa: E402

from server.audit import MemoryAuditLog  # noqa: E402
from server.database import sqlalchemy_url, upgrade  # noqa: E402
from server.governance.allocation import MemoryAllocationStore  # noqa: E402
from server.governance.catalog import CatalogService, MemoryCatalogStore  # noqa: E402
from server.workers import protocol as proto  # noqa: E402
from server.workers.hub import PostgresWorkerStateStore  # noqa: E402
from server.workers.model_operations import PostgresModelOperationStore, PushInProgress  # noqa: E402
from server.workers.model_push import ModelPushService, PushSettings  # noqa: E402
from server.workers.model_registry import MetadataCache, RegistryReader  # noqa: E402
from server.workers.registry import PostgresWorkerStore, WorkerRegistry  # noqa: E402

GIB = 1024**3
NOW = datetime(2030, 1, 1, tzinfo=timezone.utc)
HELLO = {
    "type": "hello",
    "version": "2.0",
    "capabilities": ["model_push", "auto_update", "timed_pause"],
    "runtimes": ["ollama"],
    "models": [{"name": "model-a", "runtime": "ollama"}],
    "security": {"runtimes": {"ollama": {"ok": True}}},
    "hardware": {"gpus": [{"name": "GPU", "vram_total_gb": 24, "vram_free_gb": 24}], "disk_free_bytes": 200 * GIB},
}


def _worker(database_url, name="w1"):
    registry = WorkerRegistry(PostgresWorkerStore(database_url))

    async def go():
        return (await registry.register((await registry.create_code("admin")).code, name)).worker

    return asyncio.run(go())


def test_the_store_keeps_one_active_push_per_worker_even_under_concurrency(database_url):
    upgrade(database_url)
    worker = _worker(database_url)
    store = PostgresModelOperationStore(database_url)

    async def race():
        results = await asyncio.gather(
            *(store.begin_push(worker.id, f"m{i}:1b", "admin", now=NOW) for i in range(8)), return_exceptions=True
        )
        return results

    results = asyncio.run(race())
    created = [r for r in results if not isinstance(r, Exception)]
    assert len(created) == 1 and all(isinstance(r, PushInProgress) for r in results if isinstance(r, Exception))
    busy = next(r for r in results if isinstance(r, PushInProgress))
    assert busy.operation.id == created[0].id

    async def after():
        # A finished push frees the slot; an interrupted one keeps it.
        interrupted = await store.save(replace(created[0], state="interrupted", interrupted_at=NOW))
        with pytest.raises(PushInProgress):
            await store.begin_push(worker.id, "other:1b", "admin")
        await store.save(replace(interrupted, state="failed", result_code="worker_lost", finished_at=NOW))
        return await store.begin_push(worker.id, "other:1b", "admin")

    assert asyncio.run(after()).state == "requested"


def test_a_row_round_trips_and_a_finished_row_is_never_rewritten(database_url):
    upgrade(database_url)
    worker = _worker(database_url)
    store = PostgresModelOperationStore(database_url)

    async def scenario():
        op = await store.begin_push(worker.id, "a:1", "admin@example", warnings=["too_large"], override=True, now=NOW)
        assert (op.kind, op.state, op.warnings, op.override, op.retries) == ("push", "requested", ("too_large",), True, 0)
        saved = await store.save(
            replace(op, state="downloading", bytes_done=5, bytes_total=10, progress_at=NOW + timedelta(seconds=1), retries=1)
        )
        assert (saved.state, saved.bytes_done, saved.bytes_total, saved.retries) == ("downloading", 5, 10, 1)
        assert saved.progress_at == NOW + timedelta(seconds=1)
        done = await store.save(replace(saved, state="completed", finished_at=NOW + timedelta(seconds=9)))
        assert done.finished and done.finished_at == NOW + timedelta(seconds=9)
        assert await store.save(replace(done, state="failed", result_code="late")) is None
        assert (await store.get(op.id)).state == "completed"
        refused = await store.create(worker.id, "push", "bad", "admin", "preflight_refused", warnings=["no_gpu"], result_code="cloud_model", now=NOW)
        assert refused.finished and refused.finished_at == NOW and refused.result_code == "cloud_model"
        removal = await store.create(worker.id, "removal", "a:1", "admin", "requested", now=NOW)
        assert [r.id for r in await store.pending_removals(worker.id)] == [removal.id]
        assert [r.id for r in await store.pending_removals()] == [removal.id]
        assert await store.active_push(worker.id) is None and await store.active_pushes() == []
        assert (await store.get(10**9)) is None

    asyncio.run(scenario())


def test_the_latest_fifty_finished_rows_are_kept_and_the_active_ones_never_trimmed(database_url):
    upgrade(database_url)
    worker = _worker(database_url)
    store = PostgresModelOperationStore(database_url)

    async def scenario():
        for i in range(55):
            await store.create(worker.id, "push", f"m{i}:1b", "admin", "failed", result_code="x", now=NOW + timedelta(seconds=i))
        active = await store.begin_push(worker.id, "live:1b", "admin", now=NOW + timedelta(hours=1))
        assert await store.trim(worker.id) == 5
        rows = await store.list_for(worker.id, limit=500)
        assert len(rows) == 51 and rows[0].id == active.id and rows[-1].model == "m5:1b"
        assert (await store.active_push(worker.id)).id == active.id
        assert len(await store.list_for(worker.id, limit=10)) == 10

    asyncio.run(scenario())


def test_the_rows_of_a_worker_go_with_the_worker(database_url):
    upgrade(database_url)
    worker = _worker(database_url)
    store = PostgresModelOperationStore(database_url)
    asyncio.run(store.begin_push(worker.id, "a:1", "admin"))
    engine = create_engine(sqlalchemy_url(database_url))
    with engine.begin() as conn:
        conn.execute(text('DELETE FROM "pleiades"."workers" WHERE id = :id'), {"id": worker.id})
        assert conn.execute(text('SELECT count(*) FROM "pleiades"."model_operations"')).scalar_one() == 0
    engine.dispose()


def test_the_worker_store_keeps_the_agent_version_and_capabilities_across_a_disconnect(database_url):
    upgrade(database_url)
    worker = _worker(database_url)
    store = PostgresWorkerStateStore(database_url)
    engine = create_engine(sqlalchemy_url(database_url))

    def row():
        with engine.connect() as conn:
            return conn.execute(
                text('SELECT agent_version, capabilities, state FROM "pleiades"."workers" WHERE id = :id'), {"id": worker.id}
            ).one()

    async def scenario():
        before = await store.snapshot(worker.id)
        assert before.agent_version is None and before.capabilities == frozenset() and before.state == "offline"
        assert await store.connect(worker.id, proto.parse_hello(HELLO), NOW)
        online = await store.snapshot(worker.id)
        assert online.agent_version == "2.0" and online.capabilities == frozenset(proto.REQUIRED_CAPABILITIES)
        assert online.hardware["disk_free_bytes"] == 200 * GIB and online.security["runtimes"]["ollama"]["ok"] is True
        assert online.owner_user_id is None and online.name == "w1"
        await store.disconnect(worker.id)
        after = await store.snapshot(worker.id)
        assert after.state == "offline" and after.agent_version == "2.0" and after.capabilities == online.capabilities
        # A hello without a version stores it as unknown.
        no_version = {k: v for k, v in HELLO.items() if k != "version"}
        assert await store.connect(worker.id, proto.parse_hello(no_version), NOW)
        assert (await store.snapshot(worker.id)).agent_version is None
        assert await store.snapshot("missing") is None

    asyncio.run(scenario())
    stored = row()
    assert stored.agent_version is None and stored.capabilities == sorted(proto.REQUIRED_CAPABILITIES)
    engine.dispose()


class Transport:
    def __init__(self) -> None:
        self.sent: list = []

    def is_connected(self, worker_id):
        return True

    def runtimes_of(self, worker_id):
        return frozenset({"ollama"})

    def installed_models(self, worker_id):
        return frozenset()

    async def send_model_push(self, worker_id, model, mirror=None):
        self.sent.append(("push", model))
        return True

    async def send_model_push_cancel(self, worker_id, model):
        self.sent.append(("cancel", model))
        return True

    async def send_model_remove(self, worker_id, model):
        self.sent.append(("remove", model))
        return True


def _registry_handler(request: httpx.Request) -> httpx.Response:
    if "/manifests/" in request.url.path:
        return httpx.Response(
            200,
            json={
                "config": {"digest": "sha256:" + "a" * 64, "size": 487},
                "layers": [{"mediaType": "application/vnd.ollama.image.model", "digest": "sha256:" + "b" * 64, "size": 5_000_000_000}],
            },
        )
    return httpx.Response(200, json={"model_type": "8.2B", "file_type": "Q4_K_M"})


def test_the_service_runs_a_push_through_interruption_and_a_gateway_restart_on_postgres(database_url):
    upgrade(database_url)
    worker = _worker(database_url)
    state = PostgresWorkerStateStore(database_url)
    ops = PostgresModelOperationStore(database_url)
    audit = MemoryAuditLog()
    now = [NOW]
    transport = Transport()

    def service() -> ModelPushService:
        return ModelPushService(
            state, ops, transport,
            RegistryReader(httpx.AsyncClient(transport=httpx.MockTransport(_registry_handler)), MetadataCache()),
            CatalogService(MemoryCatalogStore(), audit), MemoryAllocationStore(),
            settings=PushSettings(storage_reserve_bytes=10 * GIB), audit=audit, clock=lambda: now[0],
        )  # fmt: skip

    async def scenario():
        assert await state.connect(worker.id, proto.parse_hello(HELLO), NOW)
        first = service()
        outcome = await first.push(worker.id, "qwen3:8b", [], actor="admin@example")
        op = outcome.operation
        await first.on_progress(worker.id, proto.ModelPushProgress("qwen3:8b", 1, 2))
        assert (await ops.get(op.id)).state == "downloading"
        now[0] = NOW + timedelta(minutes=2)
        # The Gateway restarts: a new service instance runs the boot sweep, then the worker reconnects.
        second = service()
        await second.on_boot()
        interrupted = await ops.get(op.id)
        assert interrupted.state == "interrupted" and interrupted.interrupted_at == now[0]
        now[0] += timedelta(minutes=5)
        await second.on_worker_connected(worker.id)
        resent = await ops.get(op.id)
        assert (resent.state, resent.retries) == ("requested", 1)
        assert [t for t in transport.sent if t[0] == "push"] == [("push", "qwen3:8b")] * 2
        await second.on_push_result(worker.id, proto.ModelPushResult("qwen3:8b", "completed"))
        assert (await ops.get(op.id)).state == "completed"
        done = [r for r in await ops.list_for(worker.id)]
        assert [r.state for r in done] == ["completed"]

    asyncio.run(scenario())
    assert "worker.model_push_requested" in [e.action for e in audit.events]
