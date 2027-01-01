"""Worker registration codes, Worker_Tokens and the worker routes."""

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


OWNER_ID = "5b0c1f0e-3f5e-4c7e-9d2a-7a1d6f2b9c10"


def test_personal_code_makes_a_private_worker_owned_by_the_user_id():
    async def go():
        registry, _ = make()
        personal = await registry.create_code(OWNER_ID, owner_user_id=OWNER_ID.upper())
        assert personal.owner_user_id == OWNER_ID
        worker = (await registry.register(personal.code, "mine")).worker
        assert (worker.owner_user_id, worker.sharing) == (OWNER_ID, "private")
        shared = (await registry.register((await registry.create_code("admin")).code, "farm")).worker
        assert (shared.owner_user_id, shared.sharing) == (None, "shared")

    run(go())


def test_a_code_without_user_id_has_no_owner():
    async def go():
        registry, store = make()
        label = "-".join(["some", "user"]) + chr(64) + "-".join(["mail", "test"])
        code = await registry.create_code("admin")
        assert code.owner_user_id is None
        worker = (await registry.register(code.code, "farm", sharing="private")).worker
        assert (worker.owner_user_id, worker.sharing) == (None, "shared")
        assert await registry.set_sharing(worker, "private") is False
        with pytest.raises(ValueError):
            await registry.create_code("admin", owner_user_id=label)

    run(go())


def test_sharing_can_change_only_for_a_worker_with_owner_user_id():
    async def go():
        registry, _ = make()
        mine = (await registry.register((await registry.create_code(OWNER_ID, owner_user_id=OWNER_ID)).code, "m")).worker
        assert await registry.set_sharing(mine, "shared") is True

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


def test_rotation_overlap_promotion_and_expiry():
    clock = Clock()
    registry, _ = make(clock)

    async def go():
        code = (await registry.create_code("admin")).code
        reg = await registry.register(code, "w1")
        rotation = await registry.rotate(reg.worker.id, overlap=timedelta(hours=1))
        assert rotation is not None and rotation.token != reg.token
        # Both tokens work during the overlap; the new one is flagged for promotion.
        assert not (await registry.authenticate(reg.token)).uses_next_token
        assert (await registry.authenticate(rotation.token)).uses_next_token
        clock.now += timedelta(hours=2)
        assert await registry.authenticate(reg.token) is None
        assert await registry.authenticate(rotation.token) is not None
        assert await registry.promote(await registry.authenticate(rotation.token))
        assert not (await registry.authenticate(rotation.token)).uses_next_token
        assert await registry.token_usable(reg.worker.id)
        # An expiry on the current token, then revocation: nothing works.
        await registry.set_token_expiry(reg.worker.id, clock.now + timedelta(minutes=1))
        clock.now += timedelta(minutes=2)
        assert await registry.authenticate(rotation.token) is None
        assert not await registry.token_usable(reg.worker.id)
        assert await registry.rotate("unknown") is None

    run(go())


def test_cancelled_rotation_restores_the_old_token():
    registry, _ = make()

    async def go():
        reg = await registry.register((await registry.create_code("admin")).code, "w1")
        rotation = await registry.rotate(reg.worker.id, overlap=timedelta(minutes=1))
        await registry.cancel_rotation(rotation)
        assert await registry.authenticate(rotation.token) is None
        assert await registry.authenticate(reg.token) is not None

    run(go())
