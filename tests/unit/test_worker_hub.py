"""Worker WebSocket: handshake, heartbeats, jobs events and liveness."""

from __future__ import annotations

import asyncio
import json
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import FastAPI
from starlette.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from server.workers import protocol as proto
from server.workers.hub import WS_PATH, MemoryWorkerStateStore, WorkerHub, build_router
from server.workers.protocol import ProtocolError
from server.workers.registry import MemoryWorkerStore, WorkerRegistry

GPU = {"name": "Test GPU", "vram_total_gb": 24, "vram_free_gb": 20}
HELLO = {
    "type": "hello",
    "capabilities": ["model_push", "auto_update", "timed_pause"],
    "version": "1.0",
    "runtimes": ["ollama"],
    "models": [{"name": "model-a", "runtime": "ollama", "loaded": True, "max_concurrency": 2}],
    "security": {"runtimes": {"ollama": {"ok": True}}},
    "mode": "strict",
    "hardware": {"gpus": [GPU]},
}


class Clock:
    def __init__(self) -> None:
        self.now = datetime(2030, 1, 1, tzinfo=timezone.utc)

    def __call__(self) -> datetime:
        return self.now


class Env:
    def __init__(self) -> None:
        self.clock = Clock()
        self.registry = WorkerRegistry(MemoryWorkerStore(), clock=self.clock)
        self.store = MemoryWorkerStateStore()
        self.events: list[proto.JobEvent] = []
        self.changes = 0
        self.announced: list[str] = []

        async def policy(worker):
            return {"models": [{"model": "model-a", "state": "available"}]}

        async def on_change():
            self.changes += 1

        async def on_announce(hello):
            self.announced.extend(m.name for m in hello.models)

        self.allocation = {"managed": True, "models": [{"model": "model-a", "vllm_args": {}}]}
        self.allocation_results: list = []

        async def allocation(worker):
            return self.allocation

        async def on_allocation_result(worker_id, outcomes):
            self.allocation_results.append((worker_id, outcomes))

        self.hub = WorkerHub(
            self.registry,
            self.store,
            heartbeat_interval=15,
            policy_provider=policy,
            allocation_provider=allocation,
            on_allocation_result=on_allocation_result,
            on_announce=on_announce,
            on_change=on_change,
            clock=self.clock,
            hello_timeout=0.5,
        )

        async def listener(event):
            self.events.append(event)
            if event.type == proto.CHUNK:
                await self.hub.send(event.worker_id, {"type": "cancel", "job_id": event.job_id})

        self.hub.add_job_listener(listener)
        app = FastAPI()
        app.include_router(build_router(self.hub))
        self.client = TestClient(app)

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


def hello_ok(ws, message=HELLO):
    ws.send_text(json.dumps(message))
    policy = json.loads(ws.receive_text())
    assert policy["type"] == "policy"
    allocation = json.loads(ws.receive_text())  # sent right after the policy
    assert allocation["type"] == "allocation"
    assert json.loads(ws.receive_text())["type"] == "pause_state"  # sent last, before the first ``ready`` counts
    return policy


def test_allocation_is_sent_on_connect_and_a_new_model_list_replaces_the_stored_one(env):
    reg = env.register()
    with env.connect(reg.token) as ws:
        ws.send_text(json.dumps(HELLO))
        assert json.loads(ws.receive_text())["type"] == "policy"
        assert json.loads(ws.receive_text()) == {"type": "allocation", **env.allocation}
        assert json.loads(ws.receive_text())["type"] == "pause_state"
        row = env.store.rows[reg.worker.id]
        env.announced.clear()
        new = {"name": "model-b", "runtime": "ollama", "max_concurrency": 1}
        ws.send_text(json.dumps({"type": "models", "models": [new]}))
        ws.send_text(
            json.dumps({"type": "allocation_result", "models": [{"model": "model-b", "status": "ready"}, {"model": "x", "status": "refused", "code": "model_source_not_allowed"}]})
        )
        env.client.portal.call(asyncio.sleep, 0.05)
        assert list(row.models) == [("model-b", "ollama")]
        assert env.announced == ["model-b"]
        assert [(o.model, o.status, o.code) for o in env.allocation_results[0][1]] == [
            ("model-b", "ready", None),
            ("x", "refused", "model_source_not_allowed"),
        ]
        # The server pushes a changed allocation on demand.
        env.allocation = {"managed": False, "models": []}
        assert env.client.portal.call(env.hub.send_allocation, reg.worker.id) is True
        assert json.loads(ws.receive_text()) == {"type": "allocation", "managed": False, "models": []}


def test_ready_paused_flag():
    assert proto.ready_paused({"capacity": 0}) is True
    assert proto.ready_paused({"capacity": 2}) is False
    assert proto.ready_paused({"capacity": 0, "paused": False}) is False
    assert proto.ready_paused({"capacity": 3, "paused": True}) is True
    with pytest.raises(ProtocolError):
        proto.ready_paused({"capacity": 1, "paused": "no"})


def test_allocation_result_with_a_bad_status_is_a_protocol_error():
    with pytest.raises(ProtocolError):
        proto.parse_allocation_result({"models": [{"model": "a", "status": "maybe"}]})


def test_a_missing_token_is_refused_and_an_unknown_worker_token_is_told_to_enroll_again(env):
    with pytest.raises(WebSocketDisconnect):
        with env.client.websocket_connect(WS_PATH, headers={}):
            pass
    with env.client.websocket_connect(WS_PATH, headers={"Authorization": "Bearer pld_wk_unknown"}) as ws:
        with pytest.raises(WebSocketDisconnect) as closed:
            ws.receive_text()
    assert closed.value.code == 4003
    assert closed.value.reason == "enroll again"


def test_an_expired_token_is_told_to_enroll_again(env):
    reg = env.register()
    asyncio.run(env.registry.set_token_expiry(reg.worker.id, env.clock.now + timedelta(hours=1)))
    with env.connect(reg.token) as ws:
        hello_ok(ws)
    env.clock.now += timedelta(hours=2)
    with env.connect(reg.token) as ws:
        with pytest.raises(WebSocketDisconnect) as closed:
            ws.receive_text()
    assert (closed.value.code, closed.value.reason) == (4003, "enroll again")


def test_rotation_sends_token_rotate_and_the_new_token_replaces_the_old_one_on_connect(env):
    reg = env.register()
    with env.connect(reg.token) as ws:
        hello_ok(ws)
        rotation = env.client.portal.call(env.hub.rotate_token, reg.worker.id)
        message = json.loads(ws.receive_text())
        assert message["type"] == "token_rotate"
        assert message["token"] == rotation.token != reg.token
        assert message["overlap_ends_at"] == rotation.overlap_ends_at.isoformat()
    # Both tokens work inside the overlap window; the first connection with the new one promotes it.
    with env.connect(reg.token) as ws:
        hello_ok(ws)
    with env.connect(rotation.token) as ws:
        hello_ok(ws)
    with env.client.websocket_connect(WS_PATH, headers={"Authorization": f"Bearer {reg.token}"}) as ws:
        with pytest.raises(WebSocketDisconnect) as closed:
            ws.receive_text()
    assert closed.value.code == 4003
    with env.connect(rotation.token) as ws:
        hello_ok(ws)


def test_the_old_token_stops_working_when_the_overlap_ends_without_promotion(env):
    reg = env.register()
    with env.connect(reg.token) as ws:
        hello_ok(ws)
        rotation = env.client.portal.call(env.hub.rotate_token, reg.worker.id)
        assert json.loads(ws.receive_text())["type"] == "token_rotate"
    env.clock.now = rotation.overlap_ends_at + timedelta(seconds=1)
    with env.connect(reg.token) as ws:
        with pytest.raises(WebSocketDisconnect) as closed:
            ws.receive_text()
    assert closed.value.code == 4003
    with env.connect(rotation.token) as ws:
        hello_ok(ws)


def test_rotation_needs_a_connected_worker_and_changes_nothing_otherwise(env):
    reg = env.register()
    assert env.client.portal.call(env.hub.rotate_token, reg.worker.id) is None
    assert asyncio.run(env.registry.authenticate(reg.token)).id == reg.worker.id


def test_a_connection_is_closed_with_enroll_again_when_its_token_expires(env):
    reg = env.register()
    with env.connect(reg.token) as ws:
        hello_ok(ws)
        asyncio.run(env.registry.set_token_expiry(reg.worker.id, env.clock.now + timedelta(seconds=5)))
        env.clock.now += timedelta(seconds=10)
        env.client.portal.call(env.hub.sweep)
        with pytest.raises(WebSocketDisconnect) as closed:
            ws.receive_text()
    assert (closed.value.code, closed.value.reason) == (4003, "enroll again")


def test_hello_marks_the_worker_online_and_stores_inventory(env):
    reg = env.register()
    with env.connect(reg.token) as ws:
        policy = hello_ok(ws)
        assert policy["models"][0]["model"] == "model-a"
        row = env.store.rows[reg.worker.id]
        assert row.state == "paused"  # no jobs until ``ready``
        assert row.hardware["gpus"] == [{"name": "Test GPU", "vram_total_gb": 24.0, "vram_free_gb": 20.0}]
        info = row.models[("model-a", "ollama")]
        assert (info["loaded"], info["max_concurrency"], info["state"]) == (True, 2, "loaded")
        assert row.runtimes == [{"name": "ollama"}]
        assert row.security == {"runtimes": {"ollama": {"ok": True, "issues": []}}}
        assert env.announced == ["model-a"]
        assert env.hub.connected() == [reg.worker.id]

        ws.send_text(json.dumps({"type": "ready", "capacity": 3}))
        ws.send_text(json.dumps({"type": "heartbeat", "load": 0.5, "loaded_models": []}))
        env.client.portal.call(asyncio.sleep, 0.05)
        assert row.state == "online" and env.hub.capacity(reg.worker.id) == 3
        assert row.models[("model-a", "ollama")]["loaded"] is False

        ws.send_text(json.dumps({"type": "ready", "capacity": 0}))
        env.client.portal.call(asyncio.sleep, 0.05)
        assert row.state == "paused"  # an older worker without ``paused``: no free slot means paused

        # Every slot in use is busy, not paused: the worker stays online and its models stay listed.
        ws.send_text(json.dumps({"type": "ready", "capacity": 0, "paused": False}))
        env.client.portal.call(asyncio.sleep, 0.05)
        assert row.state == "online" and env.hub.capacity(reg.worker.id) == 0

        ws.send_text(json.dumps({"type": "ready", "capacity": 0, "paused": True}))
        env.client.portal.call(asyncio.sleep, 0.05)
        assert row.state == "paused"
    env.client.portal.call(asyncio.sleep, 0.05)
    assert row.state == "offline" and env.hub.connected() == []


def test_first_message_must_be_hello(env):
    reg = env.register()
    with env.connect(reg.token) as ws:
        ws.send_text(json.dumps({"type": "heartbeat"}))
        with pytest.raises(WebSocketDisconnect) as closed:
            ws.receive_text()
        assert closed.value.code == 1008


def test_a_hello_for_another_worker_id_is_refused(env):
    reg = env.register()
    with env.connect(reg.token) as ws:
        ws.send_text(json.dumps({**HELLO, "worker_id": "someone-else"}))
        with pytest.raises(WebSocketDisconnect) as closed:
            ws.receive_text()
        assert closed.value.code == 1008
    assert reg.worker.id not in env.store.rows


def test_a_silent_connection_is_closed_after_the_hello_timeout(env):
    reg = env.register()
    with env.connect(reg.token) as ws:
        with pytest.raises(WebSocketDisconnect) as closed:
            ws.receive_text()
        assert closed.value.code == 1008


def test_job_messages_reach_the_listener_and_the_server_can_answer(env):
    reg = env.register()
    with env.connect(reg.token) as ws:
        hello_ok(ws)
        ws.send_text(json.dumps({"type": "chunk", "job_id": "j1", "seq": 0, "delta": "Hi", "reasoning_delta": "think"}))
        assert json.loads(ws.receive_text()) == {"type": "cancel", "job_id": "j1"}
        ws.send_text(json.dumps({"type": "done", "job_id": "j1", "finish_reason": "stop", "usage": {"prompt_tokens": 3, "completion_tokens": 5}}))
        ws.send_text(json.dumps({"type": "error", "job_id": "j2", "code": "runtime_unavailable", "retryable": True}))
        ws.send_text(json.dumps({"type": "preempted", "job_id": "j3", "seq": 7}))
        ws.send_text(json.dumps({"type": "future-message"}))  # unknown types are ignored
        env.client.portal.call(asyncio.sleep, 0.05)
    kinds = [(e.type, e.worker_id, e.job_id) for e in env.events]
    assert kinds == [
        ("chunk", reg.worker.id, "j1"),
        ("done", reg.worker.id, "j1"),
        ("error", reg.worker.id, "j2"),
        ("preempted", reg.worker.id, "j3"),
    ]
    assert env.events[0].data == {"seq": 0, "delta": "Hi", "reasoning_delta": "think"}
    assert env.events[1].data["usage"] == {"prompt_tokens": 3, "completion_tokens": 5}
    assert env.events[2].data["retryable"] is True and env.events[3].data == {"seq": 7}


def test_an_invalid_message_closes_the_connection_and_requeues_jobs(env):
    reg = env.register()
    env.store.jobs["j1"] = {"worker_id": reg.worker.id, "state": "running"}
    with env.connect(reg.token) as ws:
        hello_ok(ws)
        ws.send_text("not json")
        with pytest.raises(WebSocketDisconnect) as closed:
            ws.receive_text()
        assert closed.value.code == 1008
    env.client.portal.call(asyncio.sleep, 0.05)
    job = env.store.jobs["j1"]
    assert (job["worker_id"], job["state"], job["attempt"], job["error_code"]) == (None, "queued", 1, "worker_lost")


def test_a_worker_without_heartbeat_for_three_intervals_is_unavailable(env):
    reg = env.register()
    other = env.register("w2")
    env.store.jobs.update(
        {
            "j1": {"worker_id": reg.worker.id, "state": "leased"},
            "j2": {"worker_id": reg.worker.id, "state": "running"},
            "j3": {"worker_id": other.worker.id, "state": "running"},
            "j4": {"worker_id": reg.worker.id, "state": "done"},
        }
    )
    with env.connect(reg.token) as ws, env.connect(other.token) as ws2:
        hello_ok(ws)
        hello_ok(ws2)
        env.clock.now += timedelta(seconds=44)
        ws2.send_text(json.dumps({"type": "heartbeat"}))
        env.client.portal.call(asyncio.sleep, 0.05)
        assert env.client.portal.call(env.hub.sweep) == []
        env.clock.now += timedelta(seconds=2)  # 46 s for w1, 2 s for w2
        assert env.client.portal.call(env.hub.sweep) == [reg.worker.id]
        assert env.store.rows[reg.worker.id].state == "offline"
        assert env.store.rows[other.worker.id].state != "offline"
        assert [env.store.jobs[j]["state"] for j in ("j1", "j2", "j3", "j4")] == ["queued", "queued", "running", "done"]
        with pytest.raises(WebSocketDisconnect) as closed:
            ws.receive_text()
        assert closed.value.code == 4001


def test_a_new_connection_replaces_the_old_one_and_requeues_its_jobs(env):
    reg = env.register()
    env.store.jobs["j1"] = {"worker_id": reg.worker.id, "state": "running"}
    with env.connect(reg.token) as first:
        hello_ok(first)
        with env.connect(reg.token) as second:
            hello_ok(second)
            with pytest.raises(WebSocketDisconnect) as closed:
                first.receive_text()
            assert closed.value.code == 4000
            assert env.store.jobs["j1"]["state"] == "queued"
            assert env.hub.connected() == [reg.worker.id]
            assert env.store.rows[reg.worker.id].state == "paused"


def test_a_revoked_worker_cannot_connect(env):
    reg = env.register()
    asyncio.run(env.registry.unregister(reg.worker))
    with env.connect(reg.token) as ws:
        with pytest.raises(WebSocketDisconnect) as closed:
            ws.receive_text()
    assert (closed.value.code, closed.value.reason) == (4003, "enroll again")


# --- protocol ------------------------------------------------------------------------------


def test_hello_validation_rejects_bad_runtime_mode_and_numbers():
    base = dict(HELLO)
    for bad in (
        {**base, "models": [{"name": "m", "runtime": "unknown"}]},
        {**base, "models": [{"name": "", "runtime": "vllm"}]},
        {**base, "models": [{"name": "m", "runtime": "vllm", "max_concurrency": 0}]},
        {**base, "mode": "lenient"},
        {**base, "hardware": {"gpus": [{"name": "g", "vram_total_gb": -1}]}},
        {**base, "hardware": {"gpus": [{"name": "g", "vram_total_gb": float("inf")}]}},
        {**base, "security": {"runtimes": {"ollama": {"ok": "yes"}}}},
    ):
        with pytest.raises(ProtocolError):
            proto.parse_hello(bad)


def test_hello_normalizes_hardware_and_deduplicates_models():
    hello = proto.parse_hello(
        {
            **HELLO,
            "models": [{"name": "m", "runtime": "vllm"}, {"name": "m", "runtime": "vllm", "loaded": True}],
            "hardware": {"gpus": [{"name": "g", "vram_total_gb": 10, "vram_free_gb": 99}], "cpu_threads": 8},
        }
    )
    assert len(hello.models) == 1 and hello.models[0].loaded is True
    assert hello.hardware == {"gpus": [{"name": "g", "vram_total_gb": 10.0, "vram_free_gb": 10.0}], "cpu_threads": 8.0}


def test_parse_message_requires_a_json_object_with_a_type():
    for raw in ("[]", "{}", '{"type": 1}', "nope", b"\xff"):
        with pytest.raises(ProtocolError):
            proto.parse_message(raw)
    assert proto.parse_message('{"type": "ready"}') == {"type": "ready"}
    with pytest.raises(ProtocolError):
        proto.parse_message(" " * (proto.MAX_MESSAGE_BYTES + 1))
