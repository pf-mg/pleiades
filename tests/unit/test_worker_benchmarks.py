"""Server side of the model measurement: protocol, storage, worker route, admin request and the hub."""
from __future__ import annotations

import asyncio
import json
from datetime import datetime, timezone

import pytest
from fastapi import FastAPI
from starlette.testclient import TestClient

from server.workers import protocol as proto
from server.workers.benchmarks import MemoryBenchmarkStore, benchmark_recorder, build_router
from server.workers.hub import WS_PATH, MemoryWorkerStateStore, WorkerHub
from server.workers.hub import build_router as build_hub_router
from server.workers.registry import MemoryWorkerStore, WorkerRegistry

LEVELS = [
    {"concurrency": 1, "fits": True, "tokens_per_second": 52.5, "ttft_p50_ms": 120.0, "ttft_p95_ms": 180.0, "peak_vram_gb": 6.5},
    {"concurrency": 4, "fits": False, "tokens_per_second": None, "ttft_p50_ms": None, "ttft_p95_ms": None, "peak_vram_gb": 3.25},
]
RESULT = {"type": "benchmark_result", "model": "m", "runtime": "ollama", "levels": LEVELS}
HELLO = {"type": "hello", "version": "1", "capabilities": ["model_push", "auto_update", "timed_pause"], "runtimes": ["ollama"], "models": [{"name": "m", "runtime": "ollama"}], "mode": "strict"}


def test_parse_result_keeps_levels_sorted():
    parsed = proto.parse_benchmark_result({**RESULT, "levels": list(reversed(LEVELS))})
    assert [lv.concurrency for lv in parsed.levels] == [1, 4]
    assert parsed.levels[1].fits is False and parsed.levels[1].peak_vram_gb == 3.25


@pytest.mark.parametrize(
    "bad",
    [
        {"model": "m", "runtime": "ollama", "levels": []},
        {"model": "m", "levels": LEVELS},
        {"model": "m", "runtime": "other", "levels": LEVELS},
        {"model": "m", "runtime": "ollama", "levels": [{"concurrency": 0}]},
        {"model": "m", "runtime": "ollama", "levels": [{"concurrency": 1, "fits": "yes"}]},
        {"runtime": "ollama", "levels": LEVELS},
    ],
)
def test_parse_result_rejects_bad_messages(bad):
    with pytest.raises(proto.ProtocolError):
        proto.parse_benchmark_result(bad)


def test_error_result_needs_no_levels():
    parsed = proto.parse_benchmark_result({"model": "m", "error": "model_not_available"})
    assert parsed.error == "model_not_available" and parsed.levels == ()


class Env:
    def __init__(self) -> None:
        self.registry = WorkerRegistry(MemoryWorkerStore())
        self.store = MemoryBenchmarkStore()
        self.hub = WorkerHub(
            self.registry,
            MemoryWorkerStateStore(),
            hello_timeout=0.5,
            on_benchmark=benchmark_recorder(self.store),
        )
        app = FastAPI()
        app.include_router(build_hub_router(self.hub))
        app.include_router(build_router(self.registry, self.store, self.hub, admin_dependency=lambda: "admin"))
        self.client = TestClient(app)

    def register(self):
        async def go():
            code = (await self.registry.create_code("admin")).code
            return await self.registry.register(code, "w1")

        return asyncio.run(go())


@pytest.fixture()
def env():
    e = Env()
    with e.client:
        yield e


def test_worker_route_stores_one_row_per_level(env):
    reg = env.register()
    reply = env.client.post(
        "/pleiades/worker/benchmarks", json=RESULT, headers={"Authorization": f"Bearer {reg.token}"}
    )
    assert reply.status_code == 201 and reply.json() == {"stored": 2}
    rows = env.store.rows
    assert [r["concurrency"] for r in rows] == [1, 4]
    assert rows[0]["worker_id"] == reg.worker.id and rows[0]["runtime"] == "ollama" and rows[0]["fits"] is True
    assert rows[1]["fits"] is False and rows[1]["peak_vram_gb"] == 3.25 and rows[1]["tokens_per_second"] is None


def test_worker_route_refuses_bad_token_and_bad_body(env):
    reg = env.register()
    assert env.client.post("/pleiades/worker/benchmarks", json=RESULT).status_code == 401
    assert env.client.post("/pleiades/worker/benchmarks", json=RESULT, headers={"Authorization": "Bearer pld_wk_nope"}).status_code == 401
    auth = {"Authorization": f"Bearer {reg.token}"}
    assert env.client.post("/pleiades/worker/benchmarks", json={"model": "m"}, headers=auth).status_code == 400
    assert env.client.post("/pleiades/worker/benchmarks", content=b"[1]", headers=auth).status_code == 400
    assert env.client.post("/pleiades/worker/benchmarks", json={"model": "m", "error": "x"}, headers=auth).status_code == 400
    assert env.store.rows == []


def test_panel_request_reaches_the_worker_and_the_result_is_stored(env):
    reg = env.register()
    url = f"/pleiades/admin/workers/{reg.worker.id}/benchmarks"
    assert env.client.post(url, json={"model": "m"}).status_code == 409  # not connected yet
    with env.client.websocket_connect(WS_PATH, headers={"Authorization": f"Bearer {reg.token}"}) as ws:
        ws.send_text(json.dumps(HELLO))
        env.client.portal.call(asyncio.sleep, 0.05)
        assert json.loads(ws.receive_text())["type"] == "pause_state"
        reply = env.client.post(url, json={"model": "m"})
        assert reply.status_code == 202
        assert json.loads(ws.receive_text()) == {"type": "benchmark", "model": "m"}
        ws.send_text(json.dumps(RESULT))
        env.client.portal.call(asyncio.sleep, 0.05)
    assert [r["concurrency"] for r in env.store.rows] == [1, 4]


def test_worker_error_result_stores_nothing(env):
    reg = env.register()
    with env.client.websocket_connect(WS_PATH, headers={"Authorization": f"Bearer {reg.token}"}) as ws:
        ws.send_text(json.dumps(HELLO))
        ws.send_text(json.dumps({"type": "benchmark_result", "model": "m", "error": "model_not_available"}))
        env.client.portal.call(asyncio.sleep, 0.05)
    assert env.store.rows == []


def test_store_keeps_the_timestamp():
    store = MemoryBenchmarkStore()
    at = datetime(2030, 1, 1, tzinfo=timezone.utc)
    asyncio.run(store.add("w", proto.parse_benchmark_result(RESULT), at))
    assert store.rows[0]["at"] == at
