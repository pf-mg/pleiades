"""The hub side of a model push: capabilities and ``agent_too_old``, Agent_Version storage, the new messages, the
Installed_Inventory, and the connection hooks that interrupt and resend a push (spec worker-model-push-and-panel,
Requirements 1.1-1.4, 1.7-1.9, 2.5, 4.1-4.4, 4.7-4.11, 5.5, 5.7).

A real ``WorkerHub`` runs behind a ``TestClient`` WebSocket, with the in-memory stores, and ``ModelPushService``
attached. The test code plays the worker.
"""
from __future__ import annotations

import asyncio
import functools
import json
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from fastapi import FastAPI
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from server.audit import MemoryAuditLog
from server.governance.allocation import MemoryAllocationStore
from server.governance.catalog import CatalogService, MemoryCatalogStore
from server.workers import protocol as proto
from server.workers.hub import (
    WS_PATH,
    MemoryWorkerStateStore,
    WorkerHub,
    auto_update_enabled_from_env,
    build_router,
    catalog_policy_provider,
)
from server.workers.model_operations import MemoryModelOperationStore
from server.workers.model_push import ModelPushService, PushSettings
from server.workers.model_registry import MetadataCache, RegistryReader
from server.workers.registry import MemoryWorkerStore, WorkerRegistry

GIB = 1024**3
CAPS = ["model_push", "auto_update", "timed_pause"]
HELLO = {
    "type": "hello",
    "version": "2.1.0",
    "capabilities": CAPS,
    "runtimes": ["ollama"],
    "models": [{"name": "model-a", "runtime": "ollama", "loaded": True, "max_concurrency": 2}],
    "security": {"runtimes": {"ollama": {"ok": True}}},
    "mode": "strict",
    "hardware": {
        "gpus": [{"name": "GPU", "vram_total_gb": 24, "vram_free_gb": 20}],
        "disk_free_bytes": 200 * GIB,
    },
}
CONFIG_DIGEST = "sha256:" + "a" * 64


def registry_handler(request: httpx.Request) -> httpx.Response:
    if "/manifests/" in request.url.path:
        return httpx.Response(
            200,
            json={
                "config": {"digest": CONFIG_DIGEST, "size": 487},
                "layers": [{"mediaType": "application/vnd.ollama.image.model", "digest": "sha256:" + "b" * 64, "size": 5_000_000_000}],
            },
        )
    return httpx.Response(200, json={"model_type": "8.2B", "file_type": "Q4_K_M"})


class Clock:
    def __init__(self) -> None:
        self.now = datetime(2030, 1, 1, tzinfo=timezone.utc)

    def __call__(self) -> datetime:
        return self.now


class Env:
    def __init__(self) -> None:
        self.clock = Clock()
        self.audit = MemoryAuditLog()
        self.registry = WorkerRegistry(MemoryWorkerStore(), clock=self.clock)
        self.store = MemoryWorkerStateStore()
        self.ops = MemoryModelOperationStore()
        self.catalog = CatalogService(MemoryCatalogStore(), self.audit)
        self.hub = WorkerHub(
            self.registry, self.store, heartbeat_interval=15, clock=self.clock, hello_timeout=0.5, audit=self.audit,
        )  # fmt: skip
        self.service = ModelPushService(
            self.store, self.ops, self.hub,
            RegistryReader(httpx.AsyncClient(transport=httpx.MockTransport(registry_handler)), MetadataCache(), mirror="mirror.internal"),
            self.catalog, MemoryAllocationStore(),
            settings=PushSettings(storage_reserve_bytes=10 * GIB), audit=self.audit, clock=self.clock,
        )  # fmt: skip
        self.hub.attach_model_operations(self.service)
        app = FastAPI()
        app.include_router(build_router(self.hub))
        self.client = TestClient(app)

    def call(self, fn, *args, **kwargs):
        return self.client.portal.call(functools.partial(fn, *args, **kwargs))

    def settle(self) -> None:
        self.client.portal.call(asyncio.sleep, 0.05)

    def register(self, name: str = "w1"):
        async def go():
            code = (await self.registry.create_code("admin")).code
            return await self.registry.register(code, name)

        return asyncio.run(go())

    def connect(self, token: str):
        return self.client.websocket_connect(WS_PATH, headers={"Authorization": f"Bearer {token}"})


@pytest.fixture()
def env():
    e = Env()
    with e.client:
        yield e


def hello(ws, message=HELLO) -> None:
    ws.send_text(json.dumps(message))
    assert json.loads(ws.receive_text())["type"] == "pause_state"  # the only message of the handshake here
    ws.send_text(json.dumps({"type": "ready", "capacity": 1}))


def start_push(env: Env, worker_id: str, model: str = "qwen3:8b"):
    return env.call(env.service.push, worker_id, model, [], actor="admin@example").operation


# --- capabilities and Agent_Version -------------------------------------------------------------


@pytest.mark.parametrize(
    ("capabilities", "missing"),
    [
        (["model_push", "auto_update"], ("timed_pause",)),
        (["auto_update", "timed_pause"], ("model_push",)),
        ([], ("model_push", "auto_update", "timed_pause")),
        (None, ("model_push", "auto_update", "timed_pause")),
    ],
)
def test_a_hello_without_every_capability_is_refused_with_agent_too_old_and_the_version(env, capabilities, missing):
    reg = env.register()
    message = {**HELLO, "capabilities": capabilities}
    if capabilities is None:
        del message["capabilities"]
    assert proto.missing_capabilities(proto.parse_hello(message)) == missing
    with env.connect(reg.token) as ws:
        ws.send_text(json.dumps(message))
        with pytest.raises(WebSocketDisconnect) as closed:
            ws.receive_text()
    assert closed.value.code == 1008 and closed.value.reason == "agent_too_old version=2.1.0"
    assert env.hub.connected() == [] and reg.worker.id not in env.store.rows  # nothing was stored for it
    event = [e for e in env.audit.events if e.action == "worker.connect"][0]
    assert event.result == "refused" and event.details == {"code": "agent_too_old", "agent_version": "2.1.0"}


def test_agent_too_old_names_an_unknown_version(env):
    reg = env.register()
    message = {k: v for k, v in HELLO.items() if k not in ("capabilities", "version")}
    with env.connect(reg.token) as ws:
        ws.send_text(json.dumps(message))
        with pytest.raises(WebSocketDisconnect) as closed:
            ws.receive_text()
    assert closed.value.reason == "agent_too_old version=unknown"


def test_the_agent_version_and_capabilities_are_stored_on_connect_and_kept_when_the_worker_leaves(env):
    reg = env.register()
    with env.connect(reg.token) as ws:
        hello(ws)
        env.settle()
        row = env.store.rows[reg.worker.id]
        assert row.agent_version == "2.1.0" and row.capabilities == frozenset(CAPS)
        snapshot = env.call(env.store.snapshot, reg.worker.id)
        assert snapshot.agent_version == "2.1.0" and snapshot.capabilities == frozenset(CAPS)
    env.settle()
    assert row.state == "offline" and row.agent_version == "2.1.0" and row.capabilities == frozenset(CAPS)


def test_a_hello_without_a_version_stores_it_as_unknown_and_replaces_an_older_value(env):
    reg = env.register()
    with env.connect(reg.token) as ws:
        hello(ws)
        env.settle()
    row = env.store.rows[reg.worker.id]
    assert row.agent_version == "2.1.0"
    with env.connect(reg.token) as ws:
        hello(ws, {k: v for k, v in HELLO.items() if k != "version"})
        env.settle()
        assert row.agent_version is None


def test_the_agent_version_is_limited_to_fifty_characters_and_capabilities_are_bounded():
    parsed = proto.parse_hello({**HELLO, "version": "v" * 80, "capabilities": [f"c{i}" for i in range(40)]})
    assert len(parsed.version) == 50 and len(parsed.capabilities) == 20
    assert all(len(c) <= 50 for c in proto.parse_hello({**HELLO, "capabilities": ["x" * 90]}).capabilities)


# --- messages from the worker -----------------------------------------------------------------


def test_a_push_reaches_the_worker_and_its_progress_and_result_update_the_operation(env):
    reg = env.register()
    with env.connect(reg.token) as ws:
        hello(ws)
        env.settle()
        op = start_push(env, reg.worker.id)
        assert op.state == "requested"
        assert json.loads(ws.receive_text()) == {"type": "model_push", "model": "qwen3:8b", "mirror": "mirror.internal"}
        ws.send_text(json.dumps({"type": "model_push_progress", "model": "qwen3:8b", "bytes_done": 10, "bytes_total": 40}))
        env.settle()
        got = asyncio.run(env.ops.get(op.id))
        assert (got.state, got.bytes_done, got.bytes_total) == ("downloading", 10, 40)
        ws.send_text(
            json.dumps({"type": "model_push_result", "model": "qwen3:8b", "status": "completed", "size_bytes": 5, "installed": [{"name": "qwen3:8b", "size_bytes": 5}]})
        )
        env.settle()
        assert asyncio.run(env.ops.get(op.id)).state == "completed"
        assert env.hub.installed_models(reg.worker.id) == frozenset({"qwen3:8b"})
        # Already installed now: a second push creates nothing.
        again = env.call(env.service.push, reg.worker.id, "qwen3:8b", [], actor="admin@example")
        assert again.status == "already_installed"


def test_cancel_reaches_the_worker_and_removal_updates_the_inventory(env):
    reg = env.register()
    with env.connect(reg.token) as ws:
        hello(ws, {**HELLO, "installed": [{"name": "old:1b", "size_bytes": 7}]})
        env.settle()
        assert env.hub.installed_models(reg.worker.id) == frozenset({"old:1b"})
        op = start_push(env, reg.worker.id)
        ws.receive_text()  # model_push
        env.call(env.service.cancel, reg.worker.id, op.id, actor="admin@example")
        assert json.loads(ws.receive_text()) == {"type": "model_push_cancel", "model": "qwen3:8b"}
        removal = env.call(env.service.remove, reg.worker.id, "old:1b", actor="admin@example").operation
        assert json.loads(ws.receive_text()) == {"type": "model_remove", "model": "old:1b"}
        ws.send_text(json.dumps({"type": "model_remove_result", "model": "old:1b", "status": "completed"}))
        env.settle()
        assert asyncio.run(env.ops.get(removal.id)).state == "completed"
        assert env.hub.installed_models(reg.worker.id) == frozenset()


def test_an_inventory_is_taken_from_the_announced_models_when_the_worker_sent_none(env):
    reg = env.register()
    with env.connect(reg.token) as ws:
        hello(ws)
        env.settle()
        assert env.hub.installed_models(reg.worker.id) == frozenset({"model-a"})
        assert env.hub.runtimes_of(reg.worker.id) == frozenset({"ollama"}) and env.hub.is_connected(reg.worker.id)
    env.settle()
    assert env.hub.installed_models(reg.worker.id) is None and not env.hub.is_connected(reg.worker.id)


def test_a_malformed_operation_message_closes_the_connection(env):
    reg = env.register()
    with env.connect(reg.token) as ws:
        hello(ws)
        env.settle()
        ws.send_text(json.dumps({"type": "model_push_result", "model": "qwen3:8b", "status": "maybe"}))
        with pytest.raises(WebSocketDisconnect):
            ws.receive_text()


# --- connection hooks ---------------------------------------------------------------------------


def test_a_dropped_connection_interrupts_the_push_and_the_next_one_sends_it_again(env):
    reg = env.register()
    with env.connect(reg.token) as ws:
        hello(ws)
        env.settle()
        op = start_push(env, reg.worker.id)
        ws.receive_text()
    env.settle()
    assert asyncio.run(env.ops.get(op.id)).state == "interrupted"
    env.clock.now += timedelta(minutes=3)
    with env.connect(reg.token) as ws:
        hello(ws)
        assert json.loads(ws.receive_text())["type"] == "model_push"
        env.settle()
        resent = asyncio.run(env.ops.get(op.id))
        assert resent.retries == 1 and resent.state == "requested"
    env.settle()
    assert asyncio.run(env.ops.get(op.id)).state == "interrupted"  # the worker dropped again


def test_a_replaced_connection_interrupts_the_push_of_the_old_one_and_resends_on_the_new_one(env):
    reg = env.register()
    with env.connect(reg.token) as first:
        hello(first)
        env.settle()
        op = start_push(env, reg.worker.id)
        first.receive_text()
        with env.connect(reg.token) as second:
            hello(second)
            assert json.loads(second.receive_text())["type"] == "model_push"
            env.settle()
            assert asyncio.run(env.ops.get(op.id)).retries == 1


def test_the_boot_sweep_runs_when_the_hub_starts():
    async def scenario():
        e = Env()
        reg = await e.registry.register((await e.registry.create_code("admin")).code, "w1")
        await e.store.connect(reg.worker.id, proto.parse_hello(HELLO), e.clock())
        op = await e.ops.begin_push(reg.worker.id, "qwen3:8b", "admin@example", now=e.clock())
        task = asyncio.ensure_future(e.hub.run())
        await asyncio.sleep(0.05)
        task.cancel()
        return (await e.ops.get(op.id)).state

    assert asyncio.run(scenario()) == "interrupted"


# --- policy ---------------------------------------------------------------------------------------


def test_the_policy_carries_the_mirror_host_and_the_auto_update_switch():
    class Catalog:
        async def list_models(self):
            return []

    async def body(**kwargs):
        return await catalog_policy_provider(Catalog(), **kwargs)(None)

    assert asyncio.run(body()) == {"models": [], "auto_update_enabled": True}
    assert asyncio.run(body(registry_mirror="mirror.internal:5000", auto_update_enabled=False)) == {
        "models": [], "auto_update_enabled": False, "registry_mirror": "mirror.internal:5000",
    }  # fmt: skip
    assert auto_update_enabled_from_env({}) is True
    assert auto_update_enabled_from_env({"PLEIADES_AUTO_UPDATE": "off"}) is False
