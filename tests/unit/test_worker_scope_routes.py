"""Model scope, schedule and rotation routes (spec distributed-inference-workers, task 3.18)."""
from __future__ import annotations

import asyncio
import json
from datetime import datetime, timezone

import pytest
from fastapi import FastAPI, HTTPException
from starlette.testclient import TestClient

from server.app import PortRoutingMiddleware
from server.audit import AuditEvent
from server.errors import install_error_handlers
from server.workers import protocol as proto
from server.workers.hub import WS_PATH, MemoryWorkerStateStore, WorkerHub, _Row
from server.workers.hub import build_router as build_hub_router
from server.workers.registry import MemoryWorkerStore, WorkerRegistry
from server.workers.scope import MemoryScopeStore, ScopeService, build_admin_router, build_worker_router

T0 = datetime(2030, 1, 1, 12, 0, tzinfo=timezone.utc)
ADMIN = "admin-session"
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


class Stack:
    def __init__(self, *, owner: str | None = OWNER) -> None:
        self.events: list[AuditEvent] = []
        self.registry = WorkerRegistry(MemoryWorkerStore(), clock=lambda: T0)
        self.state = MemoryWorkerStateStore(clock=lambda: T0)

        async def audit(event: AuditEvent) -> None:
            self.events.append(event)

        async def changed() -> None:
            return None

        self.hub = WorkerHub(self.registry, self.state, clock=lambda: T0, audit=audit, on_change=changed, hello_timeout=0.5)
        self.store = MemoryScopeStore()
        self.service = ScopeService(self.store, self.state, self.hub.rotate_token, audit=audit)
        self.worker = asyncio.run(self._register(owner))
        self.state.rows[self.worker.worker.id] = _Row()

    async def _register(self, owner: str | None):
        code = (await self.registry.create_code("admin", owner_user_id=owner)).code
        return await self.registry.register(code, "box")

    @property
    def worker_id(self) -> str:
        return self.worker.worker.id

    @property
    def auth(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self.worker.token}"}

    def app(self, *, deny: bool = False, ports: bool = True) -> FastAPI:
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

    def client(self, port: int, *, deny: bool = False) -> TestClient:
        return TestClient(self.app(deny=deny), base_url=f"http://testserver:{port}")

    def actions(self) -> list[str]:
        return [e.action for e in self.events]


@pytest.fixture()
def stack() -> Stack:
    return Stack()


def test_the_admin_sets_the_scope_and_reads_it_back_with_an_audit_entry(stack):
    admin = stack.client(4002)
    body = {"models": [{"model": " model-a ", "authorization": "authorized", "max_concurrency": 2},
                       {"model": "model-b", "authorization": "not_authorized"}]}
    response = admin.put(f"/pleiades/admin/workers/{stack.worker_id}/scope", json=body)
    assert response.status_code == 200
    assert response.json()["models"] == [
        {"model": "model-a", "authorization": "authorized", "max_concurrency": 2},
        {"model": "model-b", "authorization": "not_authorized", "max_concurrency": None},
    ]
    assert admin.get(f"/pleiades/admin/workers/{stack.worker_id}/scope").json()["models"][0]["model"] == "model-a"
    event = stack.events[-1]
    assert (event.actor, event.action, event.target, event.result) == (ADMIN, "worker.scope", stack.worker_id, "success")
    assert event.details["authorized"] == ["model-a"]


def test_an_invalid_scope_entry_is_refused(stack):
    admin = stack.client(4002)
    bad = {"models": [{"model": "m", "authorization": "maybe"}]}
    response = admin.put(f"/pleiades/admin/workers/{stack.worker_id}/scope", json=bad)
    assert response.status_code in (400, 422)
    zero = {"models": [{"model": "m", "authorization": "authorized", "max_concurrency": 0}]}
    assert admin.put(f"/pleiades/admin/workers/{stack.worker_id}/scope", json=zero).status_code in (400, 422)
    assert stack.store.scope == {}


def test_an_unknown_worker_is_404_and_the_refusal_is_audited(stack):
    response = stack.client(4002).get("/pleiades/admin/workers/nope/scope")
    assert response.status_code == 404
    assert stack.events[-1].result == "refused"


def test_a_revoked_worker_is_refused(stack):
    asyncio.run(stack.registry.revoke(stack.worker_id))
    stack.state.rows[stack.worker_id].state = "revoked"
    response = stack.client(4002).put(f"/pleiades/admin/workers/{stack.worker_id}/schedule", json={"windows": []})
    assert response.status_code == 409


def test_the_schedule_is_replaced_and_sorted_and_an_empty_list_clears_it(stack):
    admin = stack.client(4002)
    url = f"/pleiades/admin/workers/{stack.worker_id}/schedule"
    windows = [
        {"weekday": 2, "start_minute": 600, "end_minute": 700},
        {"weekday": 0, "start_minute": 0, "end_minute": 1440},
    ]
    response = admin.put(url, json={"windows": windows})
    assert response.status_code == 200
    assert [w["weekday"] for w in response.json()["schedule"]] == [0, 2]
    assert stack.events[-1].action == "worker.schedule"
    assert admin.put(url, json={"windows": []}).json()["schedule"] == []


@pytest.mark.parametrize(
    "windows",
    [
        [{"weekday": 7, "start_minute": 0, "end_minute": 60}],
        [{"weekday": 1, "start_minute": 60, "end_minute": 60}],
        [{"weekday": 1, "start_minute": 0, "end_minute": 1441}],
        [{"weekday": 1, "start_minute": 0, "end_minute": 100}, {"weekday": 1, "start_minute": 50, "end_minute": 200}],
    ],
)
def test_an_invalid_or_overlapping_window_is_refused_and_keeps_the_old_schedule(stack, windows):
    admin = stack.client(4002)
    url = f"/pleiades/admin/workers/{stack.worker_id}/schedule"
    admin.put(url, json={"windows": [{"weekday": 3, "start_minute": 0, "end_minute": 10}]})
    response = admin.put(url, json={"windows": windows})
    assert response.status_code == 400
    assert stack.events[-1].result == "refused"
    assert len(stack.store.schedule[stack.worker_id]) == 1


def test_the_owner_uses_the_worker_routes_and_the_audit_actor_is_the_owner(stack):
    client = stack.client(4001)
    response = client.put("/pleiades/worker/scope", headers=stack.auth, json={"models": [{"model": "m", "authorization": "authorized"}]})
    assert response.status_code == 200
    assert stack.events[-1].actor == OWNER
    assert client.put("/pleiades/worker/schedule", headers=stack.auth, json={"windows": []}).status_code == 200
    assert client.get("/pleiades/worker/scope").status_code == 401


def test_a_worker_without_an_owner_cannot_use_the_owner_routes():
    stack = Stack(owner=None)
    response = stack.client(4001).get("/pleiades/worker/scope", headers=stack.auth)
    assert response.status_code == 403


def test_the_admin_routes_are_not_served_on_the_worker_port_and_need_the_admin_dependency(stack):
    assert stack.client(4001).get(f"/pleiades/admin/workers/{stack.worker_id}/scope").status_code == 404
    assert stack.client(4002, deny=True).get(f"/pleiades/admin/workers/{stack.worker_id}/scope").status_code == 403


def test_a_rotation_of_a_worker_that_is_not_connected_is_refused_and_audited(stack):
    response = stack.client(4002).post(f"/pleiades/admin/workers/{stack.worker_id}/rotate")
    assert response.status_code == 409
    assert (stack.events[-1].action, stack.events[-1].result) == ("worker.token_rotate", "refused")


def test_a_rotation_sends_the_token_only_in_the_message_and_audits_it_without_the_token(stack):
    with TestClient(stack.app(ports=False)) as client, client.websocket_connect(WS_PATH, headers=stack.auth) as ws:
        ws.send_text(json.dumps(HELLO))
        while json.loads(ws.receive_text())["type"] != proto.PAUSE_STATE:
            pass
        response = client.post(f"/pleiades/admin/workers/{stack.worker_id}/rotate", json={"overlap_hours": 2})
        assert response.status_code == 200
        message = {}
        while message.get("type") != "token_rotate":
            message = json.loads(ws.receive_text())
    new_token = message["token"]
    assert new_token != stack.worker.token
    assert new_token not in response.text
    assert response.json()["rotated"] is True
    event = stack.events[-1]
    assert (event.actor, event.action, event.result) == (ADMIN, "worker.token_rotate", "success")
    assert new_token not in json.dumps(event.details)
    assert message["overlap_ends_at"] == event.details["overlap_ends_at"]
