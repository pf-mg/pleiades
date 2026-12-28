import asyncio

import pytest

from server.governance.allocation import (
    ACTIVE,
    AllocationItem,
    AllocationNotAllowed,
    AllocationRefused,
    AllocationService,
    Gpu,
    MemoryAllocationStore,
    MemoryHardwareDirectory,
    UnknownWorker,
    WorkerHardware,
    check_allocation,
    fit_workers,
    parse_hardware,
)
from server.governance.catalog import CatalogService, MemoryCatalogStore, ModelProfile, ModelState


def profile(name, **vram):
    return ModelProfile(model=name, updated_by="t", vram_gb=vram)


def worker(wid, total, free=None, owner=None):
    return WorkerHardware(wid, (Gpu("g", total, total if free is None else free),), owner)


def test_vllm_sum_must_fit_usable_vram():
    profiles = {"a": profile("a", vllm=10), "b": profile("b", vllm=14)}
    items = [AllocationItem("a", "vllm"), AllocationItem("b", "vllm")]
    assert check_allocation(items, profiles, worker("w", 24)).fits
    refused = check_allocation(items, profiles, worker("w", 23.9))
    assert not refused.fits
    assert (refused.required_gb, refused.available_gb) == (24.0, 23.9)


def test_ollama_models_are_checked_one_at_a_time():
    profiles = {"a": profile("a", ollama=10), "b": profile("b", ollama=14), "v": profile("v", vllm=8)}
    items = [AllocationItem("a", "ollama"), AllocationItem("b", "ollama")]
    assert check_allocation(items, profiles, worker("w", 14)).fits
    assert not check_allocation(items, profiles, worker("w", 13.9)).fits
    mixed = [*items, AllocationItem("v", "vllm")]
    assert check_allocation(mixed, profiles, worker("w", 22)).fits
    assert not check_allocation(mixed, profiles, worker("w", 21.9)).fits


def test_runtime_selects_the_figure_and_unknown_is_refused():
    profiles = {"a": profile("a", ollama=10, vllm=30), "q": profile("q", ollama={"q4": 5})}
    w = worker("w", 16)
    assert check_allocation([AllocationItem("a", "ollama")], profiles, w).fits
    assert not check_allocation([AllocationItem("a", "vllm")], profiles, w).fits
    missing = check_allocation([AllocationItem("x", "ollama"), AllocationItem("a", "other")], profiles, w)
    assert not missing.fits and missing.unknown == ("x", "a")


def test_fit_list_uses_free_vram():
    p = profile("a", ollama=10)
    workers = [worker("w1", 24, free=12), worker("w2", 24, free=8), worker("w3", 8)]
    assert fit_workers(p, "ollama", workers) == ["w1"]
    assert fit_workers(p, "vllm", workers) == []


def test_parse_hardware():
    hw = parse_hardware("w", '{"gpus": [{"name": "x", "vram_total_gb": 24, "vram_free_gb": 20}, "bad"]}', "owner-id")
    assert hw.total_gb == 24 and hw.free_gb == 20 and hw.owner_user_id == "owner-id"
    assert parse_hardware("w", {}).gpus == ()


async def _approve(catalog, *models):
    for model in models:
        await catalog.announce(model, "ollama")
        await catalog.set_state(model, ModelState.AVAILABLE, actor="admin")


def _service(workers):
    async def build():
        catalog = CatalogService(MemoryCatalogStore())
        await catalog.save_profile(profile("a", ollama=10), actor="admin")
        await catalog.save_profile(profile("b", ollama=20, vllm=20), actor="admin")
        await _approve(catalog, "a", "b")
        return catalog

    catalog = asyncio.run(build())
    store = MemoryAllocationStore()
    return AllocationService(catalog, MemoryHardwareDirectory(workers), store), store


def test_service_stores_active_and_refuses_with_numbers():
    service, store = _service([worker("w", 24)])

    async def run():
        rows = await service.set_allocation("w", [AllocationItem("a", "ollama")], actor="admin", actor_kind="admin")
        assert [r.state for r in rows] == [ACTIVE]
        with pytest.raises(AllocationRefused) as error:
            await service.set_allocation("w", [AllocationItem("a", "ollama"), AllocationItem("b", "vllm")], actor="admin", actor_kind="admin")
        assert (error.value.check.required_gb, error.value.check.available_gb) == (30.0, 24.0)
        assert [r.model for r in await store.list_for("w")] == ["a"]
        with pytest.raises(UnknownWorker):
            await service.set_allocation("nope", [], actor="admin", actor_kind="admin")
        assert await service.fit_workers("b", "ollama") == ["w"]

    asyncio.run(run())


def test_worker_body_sends_only_active_models_with_the_profile_arguments():
    async def build():
        catalog = CatalogService(MemoryCatalogStore())
        await catalog.save_profile(
            ModelProfile(model="a", updated_by="t", vram_gb={"vllm": 10}, vllm_args={"tensor_parallel_size": 2}), actor="admin"
        )
        await _approve(catalog, "a")
        return catalog

    catalog = asyncio.run(build())
    hardware = MemoryHardwareDirectory([worker("w", 24), worker("p", 24, owner="owner-user")])
    service = AllocationService(catalog, hardware, MemoryAllocationStore())
    notified = []

    async def listener(worker_id):
        notified.append(worker_id)

    service.add_listener(listener)

    async def run():
        assert await service.worker_body("w") == {"managed": False, "models": []}
        await service.set_allocation("w", [AllocationItem("a", "vllm")], actor="admin", actor_kind="admin")
        assert await service.worker_body("w") == {"managed": True, "models": [{"model": "a", "vllm_args": {"tensor_parallel_size": 2}}]}
        await service.set_allocation("p", [AllocationItem("a", "vllm")], actor="admin", actor_kind="admin")
        assert await service.worker_body("p") == {"managed": True, "models": [{"model": "a", "vllm_args": {"tensor_parallel_size": 2}}]}  # active at once
        assert notified == ["w", "p"]

    asyncio.run(run())


def test_admin_allocation_on_a_personal_worker_is_active_at_once():
    service, _ = _service([worker("w", 24, owner="owner-user")])

    async def run():
        by_admin = await service.set_allocation("w", [AllocationItem("a", "ollama")], actor="admin", actor_kind="admin")
        by_owner = await service.set_allocation("w", [AllocationItem("a", "ollama")], actor="owner-user", actor_kind="owner")
        assert by_admin[0].state == ACTIVE and by_owner[0].state == ACTIVE

    asyncio.run(run())


def test_policy_refuses_unavailable_models_on_shared_worker_and_audits_actor_kind():
    events = []

    async def sink(event):
        events.append(event)

    service, _ = _service([worker("w", 24), worker("p", 24, owner="o")])
    service._audit = sink

    async def run():
        await service._catalog.announce("c", "ollama")  # pending_approval
        with pytest.raises(AllocationNotAllowed) as error:
            await service.set_allocation("w", [AllocationItem("c", "ollama")], actor="admin", actor_kind="admin")
        assert error.value.result.refusals[0].model == "c"
        with pytest.raises(AllocationNotAllowed):  # an owner on a shared worker
            await service.set_allocation("w", [AllocationItem("a", "ollama")], actor="o", actor_kind="owner")
        await service.set_allocation("p", [AllocationItem("a", "ollama")], actor="o", actor_kind="owner")
        assert events[-1].details["actor_kind"] == "owner"

    asyncio.run(run())
