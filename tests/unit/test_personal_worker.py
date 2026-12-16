"""Personal workers: the personal registration code, the sharing mode and the allocation the owner accepts."""

from __future__ import annotations

import asyncio
from types import SimpleNamespace

import httpx
from fastapi import FastAPI

from server.audit import AuditEvent
from server.auth.key_status import AuthError
from server.errors import install_error_handlers
from server.governance.allocation import (
    ACTIVE,
    AllocationItem,
    AllocationService,
    Gpu,
    MemoryAllocationStore,
    MemoryHardwareDirectory,
    WorkerHardware,
)
from server.governance.catalog import CatalogService, MemoryCatalogStore, ModelProfile, ModelState
from server.workers.personal import PersonalCodeMiddleware, build_router
from server.workers.registry import MemoryWorkerStore, WorkerRegistry
from server.workers.registry import build_router as build_registry_router

OWNER = "owner-user"
CODE_PATH = "/v1/pleiades/workers/registration-code"


def run(coro):
    return asyncio.run(coro)


async def authenticate(_request, key: str):
    if key == "Bearer sk-owner":
        return SimpleNamespace(user_email=OWNER)
    raise AuthError("invalid_token")


class Env:
    def __init__(self) -> None:
        self.registry = WorkerRegistry(MemoryWorkerStore())
        self.events: list[AuditEvent] = []
        self.synced = 0
        catalog = CatalogService(MemoryCatalogStore())
        self.store = MemoryAllocationStore()
        self.allocations = AllocationService(catalog, MemoryHardwareDirectory([]), self.store)

        async def sink(event: AuditEvent) -> None:
            self.events.append(event)

        async def synced() -> None:
            self.synced += 1

        async def admin() -> str:
            return "admin"

        app = FastAPI()
        app.include_router(build_registry_router(self.registry, admin_dependency=admin, audit=sink))
        app.include_router(build_router(self.registry, self.allocations, audit=sink, on_change=synced))
        install_error_handlers(app)
        app.add_middleware(PersonalCodeMiddleware, registry=self.registry, authenticate=authenticate, audit=sink)
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")

    async def seed(self) -> "Env":
        profile = ModelProfile(model="a", updated_by="t", vram_gb={"ollama": 10})
        await self.allocations._catalog.save_profile(profile, actor="admin")
        await self.allocations._catalog.announce(profile.model, "ollama")
        await self.allocations._catalog.set_state(profile.model, ModelState.AVAILABLE, actor="admin")
        return self

    async def personal_worker(self, **body):
        made = await self.client.post(CODE_PATH, headers={"Authorization": "Bearer sk-owner"})
        reg = await self.client.post(
            "/pleiades/worker/register", json={"code": made.json()["code"], "name": "mine", **body}
        )
        return reg.json(), {"Authorization": f"Bearer {reg.json()['token']}"}

    async def institutional_worker(self):
        code = (await self.registry.create_code("admin")).code
        reg = await self.client.post("/pleiades/worker/register", json={"code": code, "name": "farm"})
        return reg.json(), {"Authorization": f"Bearer {reg.json()['token']}"}


def test_personal_code_belongs_to_the_person_the_key_names():
    async def go():
        env = await Env().seed()
        async with env.client:
            made = await env.client.post(CODE_PATH, headers={"Authorization": "Bearer sk-owner"})
            assert made.status_code == 201 and made.headers["cache-control"] == "no-store"
            assert made.json()["owner_email"] == OWNER and made.json()["code"].startswith("pld_rc_")
            reg = await env.client.post("/pleiades/worker/register", json={"code": made.json()["code"], "name": "mine"})
            assert (reg.json()["owner_email"], reg.json()["sharing"]) == (OWNER, "private")
            # The body cannot name another owner.
            other = await env.client.post(CODE_PATH, headers={"Authorization": "Bearer sk-owner"}, json={"owner_email": "x"})
            assert other.json()["owner_email"] == OWNER
        assert [e.action for e in env.events if e.action.startswith("registration_code")] == [
            "registration_code.create_personal"
        ] * 2
        assert all(made.json()["code"] not in str(e) for e in env.events)

    run(go())


def test_personal_code_needs_a_valid_key_and_a_valid_lifetime():
    async def go():
        env = await Env().seed()
        async with env.client:
            assert (await env.client.post(CODE_PATH)).status_code == 401
            assert (await env.client.post(CODE_PATH, headers={"Authorization": "Bearer nope"})).status_code == 401
            ok = {"Authorization": "Bearer sk-owner"}
            for bad in ({"ttl_seconds": 1}, {"ttl_seconds": "60"}, {"ttl_seconds": True}, [1]):
                assert (await env.client.post(CODE_PATH, headers=ok, json=bad)).status_code == 400
            assert (await env.client.post(CODE_PATH, headers=ok, content=b"{")).status_code == 400
            assert (await env.client.post(CODE_PATH, headers=ok, json={"ttl_seconds": 300})).status_code == 201
            # Other methods and paths pass through to the app.
            assert (await env.client.get(CODE_PATH, headers=ok)).status_code == 404

    run(go())


def test_the_owner_chooses_the_sharing_at_registration_and_changes_it_later():
    async def go():
        env = await Env().seed()
        async with env.client:
            body, headers = await env.personal_worker(sharing="shared")
            assert body["sharing"] == "shared"
            changed = await env.client.post("/pleiades/worker/sharing", headers=headers, json={"sharing": "private"})
            assert changed.status_code == 200 and changed.json()["sharing"] == "private" and env.synced == 1
            assert env.registry._store._workers[body["worker_id"]]["sharing"] == "private"
            invalid = await env.client.post("/pleiades/worker/sharing", headers=headers, json={"sharing": "all"})
            assert invalid.status_code in (400, 422) and env.synced == 1
            assert (await env.client.post("/pleiades/worker/sharing", json={"sharing": "shared"})).status_code == 401
            bad = await env.client.post(
                "/pleiades/worker/register", json={"code": "pld_rc_x", "name": "a", "sharing": "all"}
            )
            assert bad.status_code in (400, 422)
        assert any(e.action == "worker.sharing" and e.actor == OWNER for e in env.events)

    run(go())


def test_a_worker_without_an_owner_is_always_shared_and_cannot_use_owner_routes():
    async def go():
        env = await Env().seed()
        async with env.client:
            code = (await env.registry.create_code("admin")).code
            reg = await env.client.post(
                "/pleiades/worker/register", json={"code": code, "name": "farm", "sharing": "private"}
            )
            assert reg.json()["sharing"] == "shared" and reg.json()["owner_email"] is None
            headers = {"Authorization": f"Bearer {reg.json()['token']}"}
            for method, path, kw in (
                ("POST", "/pleiades/worker/sharing", {"json": {"sharing": "private"}}),
                ("GET", "/pleiades/worker/allocation", {}),
                ("POST", "/pleiades/worker/allocation/accept", {}),
            ):
                reply = await env.client.request(method, path, headers=headers, **kw)
                assert reply.status_code == 403, path

    run(go())


def test_the_owner_accepts_what_the_administrator_asked_for():
    async def go():
        env = await Env().seed()
        async with env.client:
            body, headers = await env.personal_worker()
            worker_id = body["worker_id"]
            env.allocations._hardware = MemoryHardwareDirectory(
                [WorkerHardware(worker_id, (Gpu("g", 24, 24),), OWNER)]
            )
            sent: list[str] = []

            async def listener(wid: str) -> None:
                sent.append(wid)

            env.allocations.add_listener(listener)
            await env.allocations.set_allocation(worker_id, [AllocationItem("a", "ollama")], actor="admin", actor_kind="admin")
            assert (await env.allocations.worker_body(worker_id))["managed"] is False

            shown = await env.client.get("/pleiades/worker/allocation", headers=headers)
            assert shown.json()["active"] == [] and shown.json()["pending"] == [{"model": "a", "requested_by": "admin"}]
            accepted = await env.client.post("/pleiades/worker/allocation/accept", headers=headers)
            assert accepted.status_code == 200 and accepted.json()["accepted"] == ["a"]
            assert [a.state for a in await env.store.list_for(worker_id)] == [ACTIVE]
            assert (await env.allocations.worker_body(worker_id))["managed"] is True
            assert sent == [worker_id, worker_id]
            again = await env.client.post("/pleiades/worker/allocation/accept", headers=headers)
            assert again.json()["accepted"] == [] and sent == [worker_id, worker_id]

    run(go())
