"""Worker liveness store and the WebSocket against a real PostgreSQL (a throwaway database)."""

from __future__ import annotations

import asyncio
import json
from datetime import datetime, timedelta, timezone

import pytest

sqlalchemy = pytest.importorskip("sqlalchemy")
from fastapi import FastAPI  # noqa: E402
from sqlalchemy import create_engine, text  # noqa: E402
from starlette.testclient import TestClient  # noqa: E402

from server.database import sqlalchemy_url, upgrade  # noqa: E402
from server.workers.hub import WS_PATH, PostgresWorkerStateStore, WorkerHub, build_router  # noqa: E402
from server.workers.protocol import parse_heartbeat, parse_hello  # noqa: E402
from server.workers.registry import PostgresWorkerStore, WorkerRegistry  # noqa: E402

HELLO = {
    "type": "hello",
    "capabilities": ["model_push", "auto_update", "timed_pause"],
    "models": [
        {"name": "model-a", "runtime": "ollama", "loaded": True, "max_concurrency": 2},
        {"name": "model-b", "runtime": "vllm"},
    ],
    "security": {"runtimes": {"ollama": {"ok": True}}},
    "mode": "strict",
    "hardware": {"gpus": [{"name": "Test GPU", "vram_total_gb": 24, "vram_free_gb": 20}]},
}


def _insert_job(conn, job_id: str, worker_id: str, state: str) -> None:
    conn.execute(
        text(
            'INSERT INTO "pleiades"."jobs" (id, user_id, model, state, worker_id, lease_expires_at) '
            "VALUES (:id, CAST('00000000-0000-4000-8000-00000000000a' AS uuid), 'model-a', :state, :w, now())"
        ),
        {"id": job_id, "state": state, "w": worker_id},
    )


def test_store_tracks_state_models_and_requeues_jobs(database_url):
    upgrade(database_url)
    engine = create_engine(sqlalchemy_url(database_url))
    registry = WorkerRegistry(PostgresWorkerStore(database_url))
    store = PostgresWorkerStateStore(database_url)
    now = datetime(2030, 1, 1, tzinfo=timezone.utc)

    async def scenario():
        worker = (await registry.register((await registry.create_code("admin")).code, "w1")).worker
        other = (await registry.register((await registry.create_code("admin")).code, "w2")).worker
        hello = parse_hello(HELLO)
        assert await store.connect(worker.id, hello, now) is True
        assert await store.connect(other.id, hello, now) is True
        assert await store.connect("missing", hello, now) is False
        return worker, other

    worker, other = asyncio.run(scenario())
    with engine.begin() as conn:
        row = conn.execute(
            text('SELECT state, hardware, security, mode FROM "pleiades"."workers" WHERE id = :id'), {"id": worker.id}
        ).one()
        assert row.state == "online" and row.mode == "strict"
        assert row.hardware["gpus"][0] == {"name": "Test GPU", "vram_total_gb": 24.0, "vram_free_gb": 20.0}
        assert row.security["runtimes"]["ollama"]["ok"] is True
        models = conn.execute(
            text('SELECT model, runtime, loaded, max_concurrency FROM "pleiades"."worker_models" WHERE worker_id = :id ORDER BY model'),
            {"id": worker.id},
        ).all()
        assert [tuple(m) for m in models] == [("model-a", "ollama", True, 2), ("model-b", "vllm", False, 1)]
        for job_id, owner, state in (("j1", worker.id, "leased"), ("j2", worker.id, "running"), ("j3", worker.id, "done"), ("j4", other.id, "running")):
            _insert_job(conn, job_id, owner, state)

    async def liveness():
        beat = parse_heartbeat({"type": "heartbeat", "loaded_models": ["model-b"], "hardware": {"gpus": [{"name": "Test GPU", "vram_total_gb": 24, "vram_free_gb": 5}]}})
        assert await store.heartbeat(worker.id, beat, now + timedelta(seconds=40)) is True
        await store.set_paused(worker.id, True)
        # Only ``other`` is older than 45 s.
        expired = await store.expire_stale(now + timedelta(seconds=50), 45)
        assert expired == [other.id]
        assert await store.heartbeat(other.id, parse_heartbeat({"type": "heartbeat"}), now) is False
        assert await store.disconnect(worker.id) == 2

    asyncio.run(liveness())
    with engine.connect() as conn:
        states = dict(conn.execute(text('SELECT id, state FROM "pleiades"."jobs"')).all())
        assert states == {"j1": "queued", "j2": "queued", "j3": "done", "j4": "queued"}
        assert conn.execute(text('SELECT count(*) FROM "pleiades"."jobs" WHERE state = \'queued\' AND worker_id IS NOT NULL')).scalar() == 0
        # A lost worker counts as a failure: attempt 1, ``worker_lost`` and a 10 s delay.
        retried = conn.execute(
            text('SELECT id, attempt, error_code, not_before > now() AS delayed FROM "pleiades"."jobs" ORDER BY id')
        ).all()
        assert [(r.id, r.attempt, r.error_code, r.delayed) for r in retried] == [
            ("j1", 1, "worker_lost", True),
            ("j2", 1, "worker_lost", True),
            ("j3", 0, None, False),
            ("j4", 1, "worker_lost", True),
        ]
        loaded = dict(conn.execute(text('SELECT model, loaded FROM "pleiades"."worker_models" WHERE worker_id = :id'), {"id": worker.id}).all())
        assert loaded == {"model-a": False, "model-b": True}
        hw = conn.execute(text('SELECT hardware FROM "pleiades"."workers" WHERE id = :id'), {"id": worker.id}).scalar()
        assert hw["gpus"][0]["vram_free_gb"] == 5.0
        assert dict(conn.execute(text('SELECT id, state FROM "pleiades"."workers"')).all()) == {worker.id: "offline", other.id: "offline"}

    # A revoked worker cannot come back online.
    asyncio.run(registry.unregister(worker))
    assert asyncio.run(store.connect(worker.id, parse_hello(HELLO), now)) is False
    engine.dispose()


def test_websocket_end_to_end(database_url):
    upgrade(database_url)
    engine = create_engine(sqlalchemy_url(database_url))
    registry = WorkerRegistry(PostgresWorkerStore(database_url))
    hub = WorkerHub(registry, PostgresWorkerStateStore(database_url), heartbeat_interval=15, hello_timeout=2)
    app = FastAPI()
    app.include_router(build_router(hub))
    reg = asyncio.run(_register(registry))
    with TestClient(app) as client:
        with client.websocket_connect(WS_PATH, headers={"Authorization": f"Bearer {reg.token}"}) as ws:
            ws.send_text(json.dumps(HELLO))
            ws.send_text(json.dumps({"type": "ready", "capacity": 1}))
            ws.send_text(json.dumps({"type": "heartbeat"}))
            client.portal.call(asyncio.sleep, 0.3)
            with engine.connect() as conn:
                assert conn.execute(text('SELECT state FROM "pleiades"."workers"')).scalar() == "online"
        client.portal.call(asyncio.sleep, 0.3)
    with engine.connect() as conn:
        assert conn.execute(text('SELECT state FROM "pleiades"."workers"')).scalar() == "offline"
    engine.dispose()


async def _register(registry: WorkerRegistry):
    return await registry.register((await registry.create_code("admin")).code, "w1")
