"""Model policy states and profiles (Requirements 12.1, 12.2, 12.5, 23.1, 23.2, 23.3)."""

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
)


def run(coro):
    return asyncio.run(coro)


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
        await service.announce("m", "vllm")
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
        await service.announce("m", "ollama")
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
        await service.announce("m", "ollama")
        return await service.set_state("m", ModelState.AVAILABLE, actor="admin")

    assert run(go()).state is ModelState.AVAILABLE
