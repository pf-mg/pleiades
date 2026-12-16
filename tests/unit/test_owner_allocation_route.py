"""Owner allocation route: PUT and GET /pleiades/worker/allocation."""

from __future__ import annotations

import asyncio

from server.governance.allocation import ACTIVE, Gpu, MemoryHardwareDirectory, WorkerHardware
from server.governance.catalog import ModelProfile, ModelState
from server.governance.fit import FitService, MemoryFitStore
from server.workers.personal import build_router
from tests.unit.test_personal_worker import Env

from fastapi import FastAPI
import httpx
from server.errors import install_error_handlers

PATH = "/pleiades/worker/allocation"


def run(coro):
    return asyncio.run(coro)


async def setup(vram: float = 24):
    env = await Env().seed()
    body, headers = await env.personal_worker()
    worker_id = body["worker_id"]
    hardware = MemoryHardwareDirectory([WorkerHardware(worker_id, (Gpu("g", vram, vram),), "owner-user")])
    env.allocations._hardware = hardware
    catalog = env.allocations._catalog
    fit_store = MemoryFitStore()
    fit_store.set_models(worker_id, [("a", "ollama")])
    fit = FitService(fit_store, catalog, hardware)
    await fit.refresh(worker_id)
    app = FastAPI()
    app.include_router(build_router(env.registry, env.allocations, fit=fit))
    install_error_handlers(app)
    client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test")
    return env, worker_id, headers, client, catalog


def test_owner_sets_allocation_and_gets_requests_and_fit():
    async def go():
        env, worker_id, headers, client, _ = await setup()
        async with client:
            pending = ModelProfile(model="new-model", updated_by="t", vram_gb={"ollama": 4})
            await env.allocations._catalog.save_profile(pending, actor="t")
            await env.allocations._catalog.announce("new-model", "ollama")
            put = await client.put(PATH, headers=headers, json={"models": ["a", "new-model"]})
            assert put.status_code == 200, put.text
            assert put.json()["model_requests"] == ["new-model"]
            assert {a["state"] for a in put.json()["allocations"]} == {ACTIVE}
            shown = (await client.get(PATH, headers=headers)).json()
            assert shown["fit"][0]["model"] == "a" and shown["fit"][0]["status"] == "fits"
            assert shown["fit"][0]["required_gb"] == 10

    run(go())


def test_blocked_model_and_too_large_return_409_and_worker_without_owner_403():
    async def go():
        env, worker_id, headers, client, catalog = await setup(vram=8)
        async with client:
            too_big = await client.put(PATH, headers=headers, json={"models": ["a"]})
            assert too_big.status_code == 409
            assert "allocation_refused" in too_big.text
            env.allocations._hardware = MemoryHardwareDirectory(
                [WorkerHardware(worker_id, (Gpu("g", 24, 24),), "owner-user")]
            )
            await catalog.set_state("a", ModelState.BLOCKED, actor="admin", reason="no")
            blocked = await client.put(PATH, headers=headers, json={"models": ["a"]})
            assert blocked.status_code == 409 and "model_not_allowed" in blocked.text
            _, inst_headers = await env.institutional_worker()
            assert (await client.put(PATH, headers=inst_headers, json={"models": ["a"]})).status_code == 403

    run(go())




def test_owner_allocation_is_audited_with_actor_kind_and_blocked_model_lists_refusals():
    async def go():
        env, worker_id, headers, client, catalog = await setup()
        seen = []

        async def sink(event):
            seen.append(event)

        env.allocations._audit = sink
        async with client:
            ok = await client.put(PATH, headers=headers, json={"models": ["a"]})
            assert ok.status_code == 200
            assert seen[-1].action == "worker_allocation.set"
            assert seen[-1].details["actor_kind"] == "owner" and seen[-1].details["state"] == ACTIVE
            await catalog.set_state("a", ModelState.BLOCKED, actor="admin", reason="license")
            refused = await client.put(PATH, headers=headers, json={"models": ["a"]})
            assert refused.status_code == 409
            details = refused.json()["details"]
            assert details["reason"] == "model_not_allowed"
            assert details["refusals"][0]["model"] == "a" and details["refusals"][0]["reason"] == "license"
            assert len(seen) == 1

    run(go())


def test_owner_cannot_set_allocation_without_credentials():
    async def go():
        _, _, _, client, _ = await setup()
        async with client:
            assert (await client.put(PATH, json={"models": ["a"]})).status_code in (401, 403)

    run(go())
