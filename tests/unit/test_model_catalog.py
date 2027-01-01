"""Model policy states and profiles."""

from __future__ import annotations

import asyncio

import pytest

from server.audit import AuditEvent
from server.governance.catalog import (
    CatalogService,
    InvalidCatalogInput,
    MemoryCatalogStore,
    ModelProfile,
    ModelState,
    UnknownModel,
    VramRequired,
    validate_vram,
)


def run(coro):
    return asyncio.run(coro)


OWNER = "2e3f5a70-0000-4000-8000-0000000000bb"


def make() -> tuple[CatalogService, list[AuditEvent], list[str]]:
    events: list[AuditEvent] = []
    changed: list[str] = []

    async def sink(event: AuditEvent) -> None:
        events.append(event)

    async def listener(model: str) -> None:
        changed.append(model)

    service = CatalogService(MemoryCatalogStore(), sink)
    service.add_listener(listener)
    return service, events, changed


def test_states_are_the_five_policy_states():
    assert {s.value for s in ModelState} == {
        "available",
        "pending_approval",
        "unavailable",
        "blocked",
        "local_only",
    }


def test_unknown_announced_model_is_pending_with_a_provisional_profile():
    service, events, changed = make()

    async def go():
        entry = await service.announce(
            "llama3:8b", "ollama", family="llama", size_b=8, quantization="Q4_K_M", context_window=8192,
            capabilities={"tools": True, "bogus": True}, vram_gb=6.5,
        )
        return entry, await service.get_profile("llama3:8b")

    entry, profile = run(go())
    assert entry.state is ModelState.PENDING_APPROVAL
    assert profile is not None and profile.provisional
    assert (profile.family, profile.size_b, profile.context_window) == ("llama", 8, 8192)
    assert profile.vram_gb == {"ollama": 6.5}
    assert profile.capabilities == {"tools": True}
    assert [e.action for e in events] == ["model.announced"]
    assert changed == ["llama3:8b"]
    assert not run(service.is_available("llama3:8b"))


def test_announcing_a_known_model_changes_nothing():
    service, events, _ = make()

    async def go():
        await service.announce("m", "vllm", vram_gb=16)
        await service.set_state("m", ModelState.AVAILABLE, actor="admin")
        events.clear()
        again = await service.announce("m", "vllm", family="other")
        return again, await service.get_profile("m")

    again, profile = run(go())
    assert again.state is ModelState.AVAILABLE
    assert profile is not None and profile.family is None
    assert events == []


def test_state_change_is_seen_by_the_next_read_and_audited():
    service, events, changed = make()

    async def go():
        await service.announce("m", "ollama", vram_gb=6.5)
        before = await service.available_models()
        await service.set_state("m", ModelState.AVAILABLE, actor="admin", origin_ip="192.0.2.1")
        during = await service.available_models()
        await service.set_state("m", ModelState.BLOCKED, actor="admin", reason="license")
        return before, during, await service.available_models(), await service.get("m")

    before, during, after, entry = run(go())
    assert before == [] and [e.model for e in during] == ["m"] and after == []
    assert entry is not None and entry.state is ModelState.BLOCKED and entry.reason == "license"
    assert [e.details["to"] for e in events if e.action == "model.state_changed"] == ["available", "blocked"]
    assert changed.count("m") == 3


def test_reason_is_required_for_unavailable_and_blocked_and_dropped_otherwise():
    service, _, _ = make()

    async def go():
        await service.announce("m", "ollama")
        with pytest.raises(InvalidCatalogInput):
            await service.set_state("m", ModelState.UNAVAILABLE, actor="admin", reason="  ")
        await service.set_state("m", ModelState.UNAVAILABLE, actor="admin", reason="maintenance")
        return await service.set_state("m", ModelState.LOCAL_ONLY, actor="admin", reason="ignored")

    assert run(go()).reason is None


def test_set_state_of_an_unknown_model_fails():
    service, _, _ = make()
    with pytest.raises(UnknownModel):
        run(service.set_state("nope", ModelState.AVAILABLE, actor="admin"))


def test_profile_create_edit_delete():
    service, events, _ = make()

    async def go():
        saved = await service.save_profile(
            ModelProfile(model=" m ", updated_by="x", tier=3, multiplier=2.5, provisional=True,
                         capabilities={"vision": True}),
            actor="admin",
        )
        edited = await service.save_profile(
            ModelProfile(model="m", updated_by="x", tier=4, multiplier=3), actor="admin"
        )
        removed = await service.delete_profile("m", actor="admin")
        return saved, edited, removed, await service.get_profile("m"), await service.delete_profile("m", actor="admin")

    saved, edited, removed, gone, removed_again = run(go())
    assert saved.model == "m" and not saved.provisional and saved.updated_by == "admin"
    assert edited.tier == 4 and edited.multiplier == 3
    assert removed is True and gone is None and removed_again is False
    assert [e.action for e in events] == [
        "model_profile.saved",
        "model_profile.saved",
        "model_profile.multiplier_changed",
        "model_profile.deleted",
    ]


@pytest.mark.parametrize(
    "bad",
    [
        {"tier": 0},
        {"tier": 5},
        {"multiplier": -1},
        {"size_b": -1},
        {"context_window": 0},
        {"capabilities": {"flying": True}},
        {"model": " "},
    ],
)
def test_invalid_profiles_are_rejected(bad):
    service, _, _ = make()
    fields = {"model": "m", "updated_by": "x", **bad}
    with pytest.raises(InvalidCatalogInput):
        run(service.save_profile(ModelProfile(**fields), actor="admin"))


def test_a_failing_listener_does_not_undo_the_change():
    service, _, _ = make()

    async def boom(model: str) -> None:
        raise RuntimeError("sync failed")

    service.add_listener(boom)

    async def go():
        await service.announce("m", "ollama", vram_gb=6.5)
        return await service.set_state("m", ModelState.AVAILABLE, actor="admin")

    assert run(go()).state is ModelState.AVAILABLE


def test_approving_a_model_without_vram_is_refused_and_the_state_is_kept():
    service, _, _ = make()

    async def go():
        await service.announce("m", "ollama")
        with pytest.raises(VramRequired) as caught:
            await service.set_state("m", ModelState.AVAILABLE, actor="admin")
        assert caught.value.code == "vram_required" and "vram_gb" in str(caught.value)
        await service.save_profile(ModelProfile(model="m", updated_by="x", vram_gb={"ollama": 6.5}), actor="admin")
        approved = await service.set_state("m", ModelState.AVAILABLE, actor="admin")
        return approved.state, (await service.get("m")).state

    assert run(go()) == (ModelState.AVAILABLE, ModelState.AVAILABLE)
    assert run(service.state_of("m")) is ModelState.AVAILABLE


def test_validate_vram_accepts_a_number_or_a_quantization_map_and_refuses_the_rest():
    ok = [
        ModelProfile(model="m", updated_by="x", vram_gb={"ollama": 0}),
        ModelProfile(model="m", updated_by="x", quantization="q4", vram_gb={"vllm": {"q4": 8}}),
    ]
    for profile in ok:
        validate_vram(profile)
    bad = [
        None,
        ModelProfile(model="m", updated_by="x"),
        ModelProfile(model="m", updated_by="x", vram_gb={"ollama": -1}),
        ModelProfile(model="m", updated_by="x", vram_gb={"ollama": True}),
        ModelProfile(model="m", updated_by="x", vram_gb={"ollama": float("nan")}),
        ModelProfile(model="m", updated_by="x", quantization="q8", vram_gb={"vllm": {"q4": 8}}),
    ]
    for profile in bad:
        with pytest.raises(VramRequired):
            validate_vram(profile)


def test_owner_announcement_is_a_model_request_with_provisional_vram_from_size():
    service, _events, _changed = make()
    size = 4 * 1024**3  # 4 GiB -> 4.4 GB with the 10% margin

    async def go():
        await service.announce("m", "ollama", size_bytes=size, worker_id="w1", owner_user_id=OWNER)
        await service.announce("m", "ollama", size_bytes=size, worker_id="w1", owner_user_id=OWNER)  # idempotent
        await service.announce("shared", "ollama", size_bytes=size, worker_id="w2")  # no owner: no request
        return await service.list_requests(), await service.get_profile("m"), await service.get_profile("shared")

    requests, profile, shared = run(go())
    assert [(r.model, r.worker_id, r.owner_user_id, r.provisional_vram_gb) for r in requests] == [
        ("m", "w1", OWNER, 4.4)
    ]
    assert profile is not None and profile.vram_gb == {"ollama": 4.4}
    assert shared is not None and shared.vram_gb == {}


def test_approved_model_leaves_the_request_list():
    service, _events, _changed = make()

    async def go():
        await service.announce("m", "ollama", size_bytes=1024**3, worker_id="w1", owner_user_id=OWNER)
        await service.set_state("m", ModelState.AVAILABLE, actor="admin")
        return await service.list_requests()

    assert run(go()) == []


def test_ocr_is_a_known_capability_and_announce_stores_backend_defaults():
    from server.governance.catalog import CAPABILITIES

    async def go():
        catalog = CatalogService(MemoryCatalogStore())
        await catalog.announce(
            "reader-1", "backend", context_window=4096, capabilities={"ocr": True}, max_input_tokens=4096, multiplier=0.5
        )
        entry = await catalog.get("reader-1")
        profile = await catalog.get_profile("reader-1")
        assert entry.state is ModelState.PENDING_APPROVAL and entry.max_input_tokens == 4096
        assert profile.capabilities == {"ocr": True} and profile.multiplier == 0.5

    assert "ocr" in CAPABILITIES
    asyncio.run(go())
