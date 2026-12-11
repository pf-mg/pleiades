"""Worker registration codes, Worker_Tokens and the worker routes (Requirements 7.5 and 9.3)."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

import httpx
import pytest
from fastapi import FastAPI

from server.audit import AuditEvent
from server.errors import install_error_handlers
from server.workers.registry import (
    CODE_PREFIX,
    TOKEN_PREFIX,
    InvalidRegistrationCode,
    InvalidWorkerName,
    MemoryWorkerStore,
    WorkerRegistry,
    build_router,
    clean_name,
    hash_secret,
)


class Clock:
    def __init__(self) -> None:
        self.now = datetime(2030, 1, 1, tzinfo=timezone.utc)

    def __call__(self) -> datetime:
        return self.now


def run(coro):
    return asyncio.run(coro)


def make(clock: Clock | None = None) -> tuple[WorkerRegistry, MemoryWorkerStore]:
    store = MemoryWorkerStore()
    return WorkerRegistry(store, clock=clock or Clock()), store


def test_register_returns_a_token_and_stores_only_its_hash():
    async def go():
        registry, store = make()
        issued = await registry.create_code("admin")
        result = await registry.register(issued.code, "  gpu  box ", "windows")
        assert issued.code.startswith(CODE_PREFIX) and result.token.startswith(TOKEN_PREFIX)
        assert result.worker.name == "gpu box"
        stored = store._workers[result.worker.id]
        assert stored["token_hash"] == hash_secret(result.token) != result.token
        assert all(issued.code not in str(v) and result.token not in str(v) for v in stored.values())
        assert all(issued.code not in k for k in store._codes)
        found = await registry.authenticate(result.token)
        assert found is not None and found.id == result.worker.id
        assert await registry.authenticate("pld_wk_unknown") is None
        assert await registry.authenticate(None) is None

    run(go())


def test_a_code_works_once():
    async def go():
        registry, _ = make()
        issued = await registry.create_code("admin")
        await registry.register(issued.code, "a")
        with pytest.raises(InvalidRegistrationCode):
            await registry.register(issued.code, "b")

    run(go())


def test_expired_and_unknown_codes_are_refused():
    async def go():
        clock = Clock()
        registry, _ = make(clock)
        issued = await registry.create_code("admin", ttl_seconds=120)
        clock.now += timedelta(seconds=121)
        with pytest.raises(InvalidRegistrationCode):
            await registry.register(issued.code, "a")
        with pytest.raises(InvalidRegistrationCode):
            await registry.register("pld_rc_nothing", "a")

    run(go())


def test_personal_code_makes_a_private_worker_with_an_owner():
    async def go():
        registry, _ = make()
        owner = "-".join(["some", "user"]) + chr(64) + "-".join(["mail", "test"])
        personal = await registry.create_code(owner, owner_email=f" {owner.upper()} ")
        worker = (await registry.register(personal.code, "mine")).worker
        assert (worker.owner_email, worker.sharing) == (owner, "private")
        shared = (await registry.register((await registry.create_code("admin")).code, "farm")).worker
        assert (shared.owner_email, shared.sharing) == (None, "shared")

    run(go())


def test_unregister_revokes_the_token():
    async def go():
        registry, _ = make()
        result = await registry.register((await registry.create_code("admin")).code, "a")
        assert await registry.unregister(result.worker) is True
        assert await registry.authenticate(result.token) is None
        assert await registry.unregister(result.worker) is False

    run(go())


@pytest.mark.parametrize("bad", ["", "   ", "x" * 101, "a\x00b"])
def test_invalid_names(bad):
    with pytest.raises(InvalidWorkerName):
        clean_name(bad)


# --- routes ------------------------------------------------------------------------------


def build_app() -> tuple[httpx.AsyncClient, WorkerRegistry, list[AuditEvent]]:
    registry, _ = make()
    events: list[AuditEvent] = []

    async def sink(event: AuditEvent) -> None:
        events.append(event)

    async def admin() -> str:
        return "admin"

    app = FastAPI()
    app.include_router(build_router(registry, admin_dependency=admin, audit=sink))
    install_error_handlers(app)
    client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")
    return client, registry, events


def test_routes_register_and_unregister():
    async def go():
        client, _, events = build_app()
        async with client:
            made = await client.post("/pleiades/admin/workers/registration-codes", json={"ttl_seconds": 600})
            assert made.status_code == 201
            code = made.json()["code"]
            reg = await client.post("/pleiades/worker/register", json={"code": code, "name": "box", "os": "windows"})
            assert reg.status_code == 201
            body = reg.json()
            token = body["token"]
            assert body["name"] == "box" and body["sharing"] == "shared"
            again = await client.post("/pleiades/worker/register", json={"code": code, "name": "box"})
            assert again.status_code == 401 and again.json()["error"] == "invalid_token"

            assert (await client.post("/pleiades/worker/unregister")).status_code == 401
            bad = await client.post("/pleiades/worker/unregister", headers={"Authorization": "Bearer pld_wk_nope"})
            assert bad.status_code == 401
            ok = await client.post("/pleiades/worker/unregister", headers={"Authorization": f"Bearer {token}"})
            assert ok.status_code == 200 and ok.json()["revoked"] is True
            gone = await client.post("/pleiades/worker/unregister", headers={"Authorization": f"Bearer {token}"})
            assert gone.status_code == 401
        assert [e.action for e in events] == [
            "registration_code.create",
            "worker.register",
            "worker.register",
            "worker.unregister",
        ]
        assert [e.result for e in events] == ["success", "success", "failure", "success"]
        assert all(code not in str(e) and token not in str(e) for e in events)

    run(go())


def test_register_rejects_a_blank_name_without_using_the_code():
    async def go():
        client, registry, _ = build_app()
        async with client:
            code = (await registry.create_code("admin")).code
            blank = await client.post("/pleiades/worker/register", json={"code": code, "name": "  "})
            assert blank.status_code == 400
            ok = await client.post("/pleiades/worker/register", json={"code": code, "name": "fine"})
            assert ok.status_code == 201

    run(go())


def test_personal_keys_do_not_authenticate_on_worker_routes():
    async def go():
        client, _, _ = build_app()
        async with client:
            for value in ("Bearer pld_abcdefghijkl", "Bearer sk-abcdefghijkl", "Basic abc"):
                r = await client.post("/pleiades/worker/unregister", headers={"Authorization": value})
                assert r.status_code == 401

    run(go())
