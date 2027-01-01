"""Admin routes of the External_Backends (spec distributed-inference-workers, task 6.15; requirements 14.1 to 14.3, 14.9, 14.11)."""
from __future__ import annotations

import asyncio
import json

import httpx
import pytest
from fastapi import FastAPI, HTTPException
from starlette.testclient import TestClient

from server.app import PortRoutingMiddleware
from server.audit import AuditEvent
from server.backends.client import BackendClient
from server.backends.registry import BackendRegistry, MemoryBackendStore
from server.backends.routes import BackendAdminService, build_admin_router
from server.backends.sync import BackendSync, MemoryBackendModelStore
from server.errors import install_error_handlers
from server.governance.catalog import CatalogService, MemoryCatalogStore, ModelProfile, ModelState

ADMIN = "admin-session"
PORTS = {4000: "client", 4001: "worker", 4002: "admin"}
SECRET = "sk-test-secret-value"
BASE = "/pleiades/admin/backends"


class FakeDispatcher:
    def __init__(self) -> None:
        self.invalidated: list[str] = []

    async def invalidate(self, instance_id: str) -> None:
        self.invalidated.append(instance_id)

    def in_flight(self, instance_id: str) -> int:
        return 0

    def available(self, instance_id: str) -> bool:
        return True


class Stack:
    def __init__(self) -> None:
        self.events: list[AuditEvent] = []
        self.listing: list[dict] = [{"id": "alpha-7b", "max_model_len": 4096}]
        self.seen_keys: list[str | None] = []
        self.models_status = 200

        async def audit(event: AuditEvent) -> None:
            self.events.append(event)

        self.registry = BackendRegistry(MemoryBackendStore(), seal=lambda k: k.encode(), open_=lambda b: b.decode())
        self.catalog = CatalogService(MemoryCatalogStore(), audit)
        self.models = MemoryBackendModelStore()
        self.dispatcher = FakeDispatcher()

        def factory(instance, key) -> BackendClient:
            def handler(request: httpx.Request) -> httpx.Response:
                self.seen_keys.append(request.headers.get("x-api-key"))
                return httpx.Response(self.models_status, json={"data": self.listing})

            return BackendClient(instance.base_url, key, transport=httpx.MockTransport(handler))

        sync = BackendSync(self.registry, self.models, self.catalog, client_factory=factory)
        self.service = BackendAdminService(self.registry, self.models, sync, self.catalog, self.dispatcher, audit=audit)

    def client(self, port: int = 4002, *, deny: bool = False) -> TestClient:
        app = FastAPI()

        def admin() -> str:
            if deny:
                raise HTTPException(403, detail={"code": "forbidden", "message": "no"})
            return ADMIN

        app.include_router(build_admin_router(self.service, admin_dependency=admin))
        install_error_handlers(app)
        app.add_middleware(PortRoutingMiddleware, port_to_listener=PORTS)
        return TestClient(app, base_url=f"http://testserver:{port}")

    def actions(self) -> list[str]:
        return [e.action for e in self.events]


@pytest.fixture()
def stack() -> Stack:
    return Stack()


def _backend(client: TestClient) -> str:
    return client.post(BASE, json={"name": "org"}).json()["id"]


def _instance(client: TestClient, backend_id: str, **extra) -> dict:
    body = {"kind": "chat", "base_url": "https://llm.example.test/v1", "concurrency_limit": 2, **extra}
    response = client.post(f"{BASE}/{backend_id}/instances", json=body)
    assert response.status_code == 201, response.text
    return response.json()


def test_registration_stores_the_instance_reads_its_models_and_never_returns_the_key(stack):
    admin = stack.client()
    backend_id = _backend(admin)

    created = _instance(admin, backend_id, api_key=SECRET)

    assert created["instance"]["has_api_key"] is True
    assert created["instance"]["insecure_channel"] is False
    assert created["instance"]["state"] == "available"
    assert created["sync"]["added"] == ["alpha-7b"]
    assert [m["model"] for m in created["instance"]["models"]] == ["alpha-7b"]
    assert created["instance"]["models"][0]["state"] == "pending_approval"
    assert stack.seen_keys == [SECRET]
    everything = json.dumps(admin.get(BASE).json()) + json.dumps(created) + json.dumps([e.details for e in stack.events])
    assert SECRET not in everything
    assert {"backend.created", "backend.instance_added"} <= set(stack.actions())


def test_an_http_base_url_is_flagged_as_an_unencrypted_channel(stack):
    admin = stack.client()
    backend_id = _backend(admin)

    plain = _instance(admin, backend_id, base_url="http://llm.example.test/v1")["instance"]
    secure = _instance(admin, backend_id)["instance"]

    assert plain["insecure_channel"] is True
    assert secure["insecure_channel"] is False
    listed = {i["id"]: i for b in admin.get(BASE).json()["backends"] for i in b["instances"]}
    assert listed[plain["id"]]["insecure_channel"] is True
    assert listed[secure["id"]]["insecure_channel"] is False


def test_a_failed_first_read_keeps_the_instance_and_records_the_error(stack):
    stack.models_status = 500
    admin = stack.client()
    backend_id = _backend(admin)

    created = _instance(admin, backend_id)

    assert created["sync"]["error"]
    assert created["instance"]["state"] == "unavailable"
    assert created["instance"]["last_error"]
    assert created["instance"]["last_probe_at"]


def test_changing_the_url_or_the_key_invalidates_the_dispatcher_and_resyncs_but_a_limit_change_does_not(stack):
    admin = stack.client()
    backend_id = _backend(admin)
    instance_id = _instance(admin, backend_id, api_key=SECRET)["instance"]["id"]
    path = f"{BASE}/{backend_id}/instances/{instance_id}"
    stack.seen_keys.clear()

    assert admin.put(path, json={"concurrency_limit": 5}).json()["instance"]["concurrency_limit"] == 5
    assert stack.dispatcher.invalidated == []
    assert stack.seen_keys == []

    moved = admin.put(path, json={"base_url": "http://other.example.test/v1"}).json()
    assert moved["instance"]["insecure_channel"] is True
    assert stack.dispatcher.invalidated == [instance_id]
    assert stack.seen_keys == [SECRET]

    rotated = admin.put(path, json={"api_key": "sk-new"}).json()
    assert rotated["instance"]["has_api_key"] is True
    assert stack.dispatcher.invalidated == [instance_id, instance_id]
    assert stack.seen_keys[-1] == "sk-new"

    cleared = admin.put(path, json={"api_key": None}).json()
    assert cleared["instance"]["has_api_key"] is False
    changes = [e.details["changed"] for e in stack.events if e.action == "backend.instance_updated"]
    assert changes == [["concurrency_limit"], ["base_url"], ["api_key"], ["api_key"]]
    assert "sk-new" not in json.dumps([e.details for e in stack.events])


def test_deleting_an_instance_or_a_backend_invalidates_the_dispatcher(stack):
    admin = stack.client()
    backend_id = _backend(admin)
    first = _instance(admin, backend_id)["instance"]["id"]
    second = _instance(admin, backend_id, base_url="https://two.example.test/v1")["instance"]["id"]

    assert admin.delete(f"{BASE}/{backend_id}/instances/{first}").status_code == 200
    assert stack.dispatcher.invalidated == [first]
    assert admin.delete(f"{BASE}/{backend_id}").status_code == 200
    assert stack.dispatcher.invalidated == [first, second]
    assert admin.get(BASE).json() == {"backends": []}
    assert {"backend.instance_deleted", "backend.deleted"} <= set(stack.actions())


def test_manual_sync_reads_the_models_again_and_restores_an_unavailable_instance(stack):
    admin = stack.client()
    backend_id = _backend(admin)
    instance_id = _instance(admin, backend_id)["instance"]["id"]
    path = f"{BASE}/{backend_id}/instances/{instance_id}"
    stack.models_status = 500
    assert admin.post(f"{path}/sync").json()["instance"]["state"] == "unavailable"

    stack.models_status = 200
    stack.listing = [{"id": "alpha-7b", "max_model_len": 4096}, {"id": "beta-3b", "max_model_len": 2048}]
    done = admin.post(f"{path}/sync").json()

    assert done["sync"]["added"] == ["beta-3b"]
    assert done["instance"]["state"] == "available"
    assert done["instance"]["last_error"] is None
    assert instance_id in stack.dispatcher.invalidated
    assert admin.get(path).json()["state"] == "available"


def test_a_backend_model_is_blocked_through_the_instance_route_and_an_unlisted_model_is_refused(stack):
    admin = stack.client()
    backend_id = _backend(admin)
    instance_id = _instance(admin, backend_id)["instance"]["id"]
    path = f"{BASE}/{backend_id}/instances/{instance_id}/models"

    blocked = admin.put(path, json={"model": "alpha-7b", "state": "blocked", "reason": "not reviewed"})
    assert blocked.status_code == 200
    assert blocked.json()["state"] == "blocked"
    assert admin.get(f"{BASE}/{backend_id}/instances/{instance_id}").json()["models"][0]["reason"] == "not reviewed"
    assert "model.state_changed" in stack.actions()

    assert admin.put(path, json={"model": "unknown-model", "state": "blocked", "reason": "x"}).status_code == 404
    assert admin.put(path, json={"model": "alpha-7b", "state": "bogus"}).status_code == 400
    assert admin.put(path, json={"model": "alpha-7b", "state": "blocked"}).status_code == 400


def test_a_backend_model_whose_profile_has_a_vram_figure_is_approved(stack):
    admin = stack.client()
    backend_id = _backend(admin)
    instance_id = _instance(admin, backend_id)["instance"]["id"]
    path = f"{BASE}/{backend_id}/instances/{instance_id}/models"
    asyncio.run(stack.catalog.save_profile(ModelProfile(model="alpha-7b", updated_by=ADMIN, vram_gb={"backend": 1.0}), actor=ADMIN))

    approved = admin.put(path, json={"model": "alpha-7b", "state": "available"})

    assert approved.status_code == 200
    assert approved.json()["state"] == ModelState.AVAILABLE.value
    assert admin.get(f"{BASE}/{backend_id}/instances/{instance_id}").json()["models"][0]["state"] == "available"

def test_invalid_input_unknown_ids_and_duplicates_are_refused_with_codes(stack):
    admin = stack.client()
    backend_id = _backend(admin)

    assert admin.post(BASE, json={"name": "org"}).status_code == 409
    assert admin.post(f"{BASE}/{backend_id}/instances", json={"kind": "chat", "base_url": "ftp://x", "concurrency_limit": 1}).status_code == 400
    assert admin.post(f"{BASE}/{backend_id}/instances", json={"kind": "video", "base_url": "https://x.example.test", "concurrency_limit": 1}).status_code == 400
    assert admin.post(f"{BASE}/{backend_id}/instances", json={"kind": "chat", "base_url": "https://x.example.test", "concurrency_limit": 0}).status_code in (400, 422)
    assert admin.post(f"{BASE}/00000000-0000-4000-8000-000000000001/instances", json={"kind": "chat", "base_url": "https://x.example.test", "concurrency_limit": 1}).status_code == 404
    other = _backend_named(admin, "second")
    instance_id = _instance(admin, backend_id)["instance"]["id"]
    assert admin.get(f"{BASE}/{other}/instances/{instance_id}").status_code == 404
    assert admin.delete(f"{BASE}/{backend_id}/instances/not-an-id").status_code == 404


def _backend_named(client: TestClient, name: str) -> str:
    return client.post(BASE, json={"name": name}).json()["id"]


def test_the_routes_answer_only_on_the_admin_port_and_to_an_administrator(stack):
    assert stack.client(4000).get(BASE).status_code == 404
    assert stack.client(4001).get(BASE).status_code == 404
    assert stack.client(4002, deny=True).get(BASE).status_code == 403
    assert stack.client(4002, deny=True).post(BASE, json={"name": "x"}).status_code == 403
    assert stack.events == []
