"""Pause routes, Pause_Sweep and ``pause_state`` of the Gateway (spec worker-model-push-and-panel, Requirement 24)."""
from __future__ import annotations

import asyncio
import json
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import FastAPI, HTTPException
from starlette.testclient import TestClient

from server.admin.error_codes import ERROR_CODES
from server.app import PortRoutingMiddleware
from server.audit import AuditEvent
from server.errors import install_error_handlers
from server.workers import protocol as proto
from server.workers.hub import WS_PATH, MemoryWorkerStateStore, WorkerHub, _Row
from server.workers.hub import build_router as build_hub_router
from server.workers.pause_routes import PauseService, build_admin_router, build_worker_router
from server.workers.registry import MemoryWorkerStore, WorkerRegistry

T0 = datetime(2030, 1, 1, 12, 0, tzinfo=timezone.utc)
ADMIN = "admin@example"
OWNER = "2e3f5a70-0000-4000-8000-0000000000aa"
PORTS = {4000: "client", 4001: "worker", 4002: "admin"}
HELLO = {
    "type": "hello",
    "capabilities": ["model_push", "auto_update", "timed_pause"],
    "version": "1.0",
    "runtimes": ["ollama"],
    "models": [{"name": "model-a", "runtime": "ollama", "loaded": True, "max_concurrency": 2}],
    "security": {"runtimes": {"ollama": {"ok": True}}},
    "mode": "strict",
    "hardware": {"gpus": [{"name": "GPU", "vram_total_gb": 24, "vram_free_gb": 20}]},
}


class Clock:
    def __init__(self) -> None:
        self.now = T0

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **delta: float) -> None:
        self.now += timedelta(**delta)


class Stack:
    def __init__(self, *, owner: str | None = None, deny: bool = False) -> None:
        self.clock = Clock()
        self.events: list[AuditEvent] = []
        self.notified: list[str] = []
        self.registry = WorkerRegistry(MemoryWorkerStore(), clock=self.clock)
        self.store = MemoryWorkerStateStore(clock=self.clock)

        async def audit(event: AuditEvent) -> None:
            self.events.append(event)

        async def changed() -> None:
            return None

        self.hub = WorkerHub(self.registry, self.store, clock=self.clock, audit=audit, on_change=changed, hello_timeout=0.5)

        async def notify(worker_id: str) -> None:
            self.notified.append(worker_id)
            await self.hub.pause_changed(worker_id)

        self.service = PauseService(self.store, notify, audit=audit)
        self.worker = asyncio.run(self._register(owner))
        self.store.rows[self.worker.worker.id] = _Row()
        self.deny = deny

    async def _register(self, owner: str | None):
        code = (await self.registry.create_code("admin", owner_user_id=owner)).code
        return await self.registry.register(code, "box")

    @property
    def worker_id(self) -> str:
        return self.worker.worker.id

    def app(self, *, ports: bool = False, deny: bool = False) -> FastAPI:
        app = FastAPI()

        def admin():
            if deny:
                raise HTTPException(403, detail={"code": "forbidden", "message": "no"})
            return ADMIN

        app.include_router(build_hub_router(self.hub))
        app.include_router(build_worker_router(self.registry, self.service))
        app.include_router(build_admin_router(self.service, admin_dependency=admin))
        install_error_handlers(app)
        if ports:
            app.add_middleware(PortRoutingMiddleware, port_to_listener=PORTS)
        return app

    def client(self, *, port: int = 4001, deny: bool = False) -> TestClient:
        return TestClient(self.app(ports=True, deny=deny), base_url=f"http://testserver:{port}")

    @property
    def auth(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.worker.token}"}

    def actions(self) -> list[str]:
        return [e.action for e in self.events]


@pytest.fixture()
def stack() -> Stack:
    return Stack()


def owner_pause(stack: Stack, seconds, client: TestClient | None = None):
    return (client or stack.client()).post("/pleiades/worker/pause", json={"duration_seconds": seconds}, headers=stack.auth)


def admin_pause(stack: Stack, seconds, client: TestClient | None = None):
    return (client or stack.client(port=4002)).post(f"/pleiades/admin/workers/{stack.worker_id}/pause", json={"duration_seconds": seconds})


# --- starting a pause -------------------------------------------------------------------------------------------


def test_the_owner_pause_uses_the_gateway_clock_and_answers_the_deadline_the_remaining_time_and_its_time(stack):
    response = owner_pause(stack, 3600)
    assert response.status_code == 200
    body = response.json()
    assert body["paused_until"] == (T0 + timedelta(hours=1)).isoformat()
    assert (body["remaining_seconds"], body["duration_seconds"], body["paused_by"]) == (3600, 3600, "owner")
    assert body["server_time"] == T0.isoformat()


def test_a_time_sent_by_the_caller_is_never_read(stack):
    response = stack.client().post(
        "/pleiades/worker/pause",
        json={"duration_seconds": 1800, "paused_until": "2099-01-01T00:00:00+00:00", "server_time": "2000-01-01T00:00:00+00:00"},
        headers=stack.auth,
    )
    assert response.json()["paused_until"] == (T0 + timedelta(minutes=30)).isoformat()


@pytest.mark.parametrize(
    ("payload", "code", "status"),
    [
        (None, "pause_duration_required", 400),
        ({}, "pause_duration_required", 400),
        ({"duration_seconds": None}, "pause_duration_required", 400),
        ({"duration_seconds": 2700}, "invalid_pause_duration", 400),
        ({"duration_seconds": 32400}, "invalid_pause_duration", 400),
        ({"duration_seconds": 0}, "invalid_pause_duration", 400),
        ({"duration_seconds": -1800}, "invalid_pause_duration", 400),
        ({"duration_seconds": "3600"}, "invalid_pause_duration", 400),
        ({"duration_seconds": 3600.0}, "invalid_pause_duration", 400),
        ({"duration_seconds": True}, "invalid_pause_duration", 400),
        ([1800], "invalid_pause_duration", 400),
    ],
)
@pytest.mark.parametrize("who", ["owner", "admin"])
def test_a_missing_or_invalid_duration_is_refused_with_its_code_and_nothing_is_stored(stack, payload, code, status, who):
    if who == "owner":
        response = stack.client().post("/pleiades/worker/pause", json=payload, headers=stack.auth)
    else:
        response = stack.client(port=4002).post(f"/pleiades/admin/workers/{stack.worker_id}/pause", json=payload)
    assert response.status_code == status and response.json()["error"] == code
    assert stack.store.pauses == {} and stack.events == []
    assert code in ERROR_CODES


def test_a_malformed_body_is_an_invalid_duration(stack):
    response = stack.client().post("/pleiades/worker/pause", content=b"{nope", headers=stack.auth)
    assert response.status_code == 400 and response.json()["error"] == "invalid_pause_duration"


def test_a_second_pause_is_refused_with_the_remaining_time_whoever_started_the_first(stack):
    assert owner_pause(stack, 3600).status_code == 200
    stack.clock.advance(minutes=20)
    again = owner_pause(stack, 1800)
    assert again.status_code == 409 and again.json()["error"] == "already_paused"
    assert again.json()["details"]["remaining_seconds"] == 2400
    refused_admin = admin_pause(stack, 1800)
    assert refused_admin.status_code == 409 and refused_admin.json()["details"]["remaining_seconds"] == 2400
    assert stack.actions() == ["worker.pause_started"]


def test_a_pause_can_start_again_once_the_first_one_has_passed_its_deadline(stack):
    owner_pause(stack, 1800)
    stack.clock.advance(minutes=31)
    assert admin_pause(stack, 3600).status_code == 200
    assert stack.store.pauses[stack.worker_id].paused_by == "admin"


def test_the_pause_is_audited_with_the_actor_the_duration_and_the_deadline_and_never_a_token(stack):
    owner_pause(stack, 7200)
    event = stack.events[-1]
    assert (event.action, event.target, event.result) == ("worker.pause_started", stack.worker_id, "success")
    assert event.actor == stack.worker_id  # a worker without an Owner is named by its id
    assert event.details == {"duration_seconds": 7200, "paused_until": (T0 + timedelta(hours=2)).isoformat(), "paused_by": "owner"}
    assert stack.worker.token not in json.dumps([vars(e) for e in stack.events], default=str)


def test_the_owner_of_a_worker_is_audited_by_the_user_id_and_never_by_an_e_mail():
    stack = Stack(owner=OWNER)
    owner_pause(stack, 1800)
    assert stack.events[-1].actor == OWNER


def test_the_admin_can_pause_a_worker_with_an_owner_and_one_without_it_from_the_same_list():
    for owner in (OWNER, None):
        stack = Stack(owner=owner)
        response = admin_pause(stack, 28800)
        assert response.status_code == 200 and response.json()["paused_by"] == "admin"
        assert stack.events[-1].actor == ADMIN
        assert admin_pause(stack, 14400).json()["error"] == "already_paused"


def test_an_unknown_and_a_removed_worker_are_refused_by_the_admin_route(stack):
    ghost = stack.client(port=4002).post("/pleiades/admin/workers/ghost/pause", json={"duration_seconds": 1800})
    assert (ghost.status_code, ghost.json()["error"]) == (404, "worker_not_found")
    stack.store.revoked.add(stack.worker_id)
    gone = admin_pause(stack, 1800)
    assert (gone.status_code, gone.json()["error"]) == (409, "worker_revoked")


# --- ending a pause ---------------------------------------------------------------------------------------------


def test_the_owner_ends_an_owner_pause_at_once_and_it_is_audited_with_the_remaining_time(stack):
    owner_pause(stack, 3600)
    stack.clock.advance(minutes=10)
    response = stack.client().post("/pleiades/worker/resume", headers=stack.auth)
    assert response.status_code == 200 and response.json()["ended"] is True and response.json()["remaining_seconds"] == 3000
    event = stack.events[-1]
    assert (event.action, event.details["by"], event.details["remaining_seconds"]) == ("worker.pause_ended", "owner", 3000)
    assert stack.store.pauses == {}


def test_resume_with_no_pause_changes_nothing_and_writes_no_audit_record(stack):
    response = stack.client().post("/pleiades/worker/resume", headers=stack.auth)
    assert response.status_code == 200 and response.json()["ended"] is False
    assert stack.events == []


def test_the_owner_cannot_end_an_admin_pause_but_the_admin_can_end_any_pause(stack):
    admin_pause(stack, 3600)
    refused = stack.client().post("/pleiades/worker/resume", headers=stack.auth)
    assert (refused.status_code, refused.json()["error"]) == (409, "pause_set_by_admin")
    assert stack.worker_id in stack.store.pauses
    ended = stack.client(port=4002).post(f"/pleiades/admin/workers/{stack.worker_id}/resume")
    assert ended.status_code == 200 and ended.json()["ended"] is True
    event = stack.events[-1]
    assert (event.action, event.actor, event.details["by"], event.details["paused_by"]) == ("worker.pause_ended", ADMIN, "admin", "admin")


def test_the_admin_ends_an_owner_pause_early(stack):
    owner_pause(stack, 1800)
    ended = stack.client(port=4002).post(f"/pleiades/admin/workers/{stack.worker_id}/resume")
    assert ended.json()["remaining_seconds"] == 1800
    assert (stack.events[-1].details["by"], stack.events[-1].details["paused_by"]) == ("admin", "owner")


def test_a_non_admin_caller_is_refused_and_nothing_changes(stack):
    client = stack.client(port=4002, deny=True)
    assert admin_pause(stack, 1800, client).status_code == 403
    assert client.post(f"/pleiades/admin/workers/{stack.worker_id}/resume").status_code == 403
    assert stack.store.pauses == {} and stack.events == []


def test_the_worker_routes_need_the_worker_token(stack):
    assert stack.client().post("/pleiades/worker/pause", json={"duration_seconds": 1800}).status_code == 401
    assert stack.client().post("/pleiades/worker/resume", headers={"Authorization": "Bearer pld_wk_wrong"}).status_code == 401


@pytest.mark.parametrize(
    ("method", "path", "good_port", "bad_ports"),
    [
        ("POST", "/pleiades/worker/pause", 4001, (4000, 4002)),
        ("POST", "/pleiades/worker/resume", 4001, (4000, 4002)),
        ("POST", "/pleiades/admin/workers/w1/pause", 4002, (4000, 4001)),
        ("POST", "/pleiades/admin/workers/w1/resume", 4002, (4000, 4001)),
    ],
)
def test_each_pause_route_exists_only_on_its_own_listener(stack, method, path, good_port, bad_ports):
    path = path.replace("/w1/", f"/{stack.worker_id}/")
    for port in bad_ports:
        response = stack.client(port=port).request(method, path, json={"duration_seconds": 1800}, headers=stack.auth)
        assert response.status_code == 404 and response.json()["error"] == "not_found"
    assert stack.store.pauses == {} and stack.events == []
    assert stack.client(port=good_port).request(method, path, json={"duration_seconds": 1800}, headers=stack.auth).status_code != 404


# --- the sweep ---------------------------------------------------------------------------------------------------


def test_the_sweep_ends_an_expired_pause_while_the_worker_is_offline_and_audits_it_as_the_system(stack):
    owner_pause(stack, 1800)
    stack.clock.advance(minutes=29)
    assert asyncio.run(stack.hub.sweep_pauses()) == []
    stack.clock.advance(minutes=2)
    assert asyncio.run(stack.hub.sweep_pauses()) == [stack.worker_id]
    assert stack.store.pauses == {}
    event = stack.events[-1]
    assert (event.action, event.actor, event.target) == ("worker.pause_expired", "system", stack.worker_id)
    assert asyncio.run(stack.hub.sweep_pauses()) == []  # one event per pause


def test_a_gateway_restart_catches_up_on_every_pause_that_expired_meanwhile(stack):
    admin_pause(stack, 1800)
    stack.clock.advance(hours=3)
    restarted = WorkerHub(stack.registry, stack.store, clock=stack.clock, audit=stack.hub._audit)
    assert asyncio.run(restarted.sweep_pauses()) == [stack.worker_id]
    assert stack.actions() == ["worker.pause_started", "worker.pause_expired"]


def test_an_expired_pause_no_longer_counts_before_the_sweep_runs(stack):
    owner_pause(stack, 1800)
    stack.clock.advance(minutes=31)
    assert asyncio.run(stack.store.current_pause(stack.worker_id)).state is None


# --- pause_state on the connection ------------------------------------------------------------------------------


def _handshake(ws) -> dict:
    ws.send_text(json.dumps(HELLO))
    messages = []
    while True:
        message = json.loads(ws.receive_text())
        messages.append(message)
        if message["type"] == proto.PAUSE_STATE:
            return {"all": messages, "pause_state": message}


def test_the_current_pause_is_sent_after_hello_and_before_the_first_ready(stack):
    owner_pause(stack, 3600)
    stack.clock.advance(minutes=5)
    with TestClient(stack.app()) as client, client.websocket_connect(WS_PATH, headers=stack.auth) as ws:
        sent = _handshake(ws)["pause_state"]
        assert sent["paused"] is True and sent["paused_by"] == "owner" and sent["duration_seconds"] == 3600
        assert sent["remaining_seconds"] == 3300 and sent["paused_until"] == (T0 + timedelta(hours=1)).isoformat()
        assert sent["server_time"] == stack.clock.now.isoformat()


def test_a_worker_with_no_pause_is_told_so_and_the_gateway_state_wins_over_a_local_one(stack):
    with TestClient(stack.app()) as client, client.websocket_connect(WS_PATH, headers=stack.auth) as ws:
        sent = _handshake(ws)["pause_state"]
        assert sent["paused"] is False and sent["server_time"] == T0.isoformat()


def test_a_change_of_the_pause_is_sent_to_a_connected_worker(stack):
    with TestClient(stack.app()) as client, client.websocket_connect(WS_PATH, headers=stack.auth) as ws:
        _handshake(ws)
        assert client.post(f"/pleiades/admin/workers/{stack.worker_id}/pause", json={"duration_seconds": 1800}).status_code == 200
        assert json.loads(ws.receive_text())["paused_by"] == "admin"
        stack.clock.advance(minutes=31)
        client.portal.call(stack.hub.sweep_pauses)
        assert json.loads(ws.receive_text())["paused"] is False


def test_a_ready_that_says_not_paused_never_clears_the_pause(stack):
    owner_pause(stack, 3600)
    with TestClient(stack.app()) as client, client.websocket_connect(WS_PATH, headers=stack.auth) as ws:
        _handshake(ws)
        ws.send_text(json.dumps({"type": "ready", "capacity": 2, "paused": False}))
        client.portal.call(asyncio.sleep, 0.05)
    assert asyncio.run(stack.store.current_pause(stack.worker_id)).state is not None


def test_a_removed_worker_has_no_pause_left():
    stack = Stack()
    owner_pause(stack, 1800)
    stack.store.revoked.add(stack.worker_id)
    assert asyncio.run(stack.store.current_pause(stack.worker_id)).state is None
