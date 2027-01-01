"""Choice, affinity, decision log and gateway hook of the Auto model."""

from __future__ import annotations

import asyncio
import pytest

from server.governance.catalog import CatalogService, MemoryCatalogStore, ModelProfile, ModelState
from server.governance.model_catalog import MemoryWorkerDirectory, ModelCatalog, WorkerOffer
from server.provider.auto import Needs
from server.provider.auto_router import (
    AffinityCache,
    AutoUnavailable,
    AutoRouter,
    Candidate,
    MemoryDecisionStore,
    choose,
    REQUESTED_MODEL_KEY,
    ROUTED_KEY,
    rewrite_request,
    routed_headers,
)

SIMPLE = "what is the capital of france"
HARD = "step by step, think through and compare and contrast the architecture of a distributed database"


def cand(model, tier, caps=(), capacity=1, load=0, public=None):
    return Candidate(model, public or model, tier, frozenset(caps), capacity, load)


def test_choose_takes_the_lowest_adequate_tier_with_free_capacity():
    models = [cand("big", 3), cand("small", 1), cand("mid", 2)]
    assert choose(2, Needs(), models).candidate.model == "mid"


def test_choose_skips_a_busy_tier_for_a_free_higher_one():
    models = [cand("mid", 2, load=1), cand("big", 3)]
    picked = choose(2, Needs(), models)
    assert picked.candidate.model == "big" and not picked.downgraded


def test_choose_breaks_a_tie_by_the_smallest_relative_queue():
    models = [cand("a", 2, capacity=4, load=1), cand("b", 2, capacity=2, load=1)]
    assert choose(2, Needs(), models).candidate.model == "a"
    models = [cand("a", 2, capacity=4, load=3), cand("b", 2, capacity=8, load=2)]
    assert choose(2, Needs(), models).candidate.model == "b"


def test_choose_with_everything_busy_queues_on_the_lowest_adequate_tier():
    models = [cand("mid", 2, load=1), cand("big", 3, load=1)]
    assert choose(2, Needs(), models).candidate.model == "mid"


def test_choose_downgrades_to_the_nearest_tier_below_and_says_so():
    models = [cand("one", 1), cand("two", 2)]
    picked = choose(4, Needs(), models)
    assert picked.candidate.model == "two" and picked.downgraded


def test_choose_requires_the_capabilities_of_the_request():
    models = [cand("text", 1), cand("seeing", 3, caps={"vision"}), cand("tool", 2, caps={"tools", "vision"})]
    assert choose(1, Needs(vision=True), models).candidate.model == "tool"
    assert choose(1, Needs(tools=True), models).candidate.model == "tool"
    assert choose(1, Needs(vision=True, tools=True), [cand("text", 1)]) is None


def test_choose_without_models_returns_nothing():
    assert choose(2, Needs(), []) is None


def test_affinity_expires_and_is_per_person_and_session():
    now = [0.0]
    cache = AffinityCache(ttl_seconds=10, clock=lambda: now[0])
    cache.put("User-Ana", "s1", "m")
    assert cache.get("user-ana", "s1") == "m"
    assert cache.get("User-Ana", "s2") is None
    assert cache.get("user-bob", "s1") is None
    now[0] = 10.0
    assert cache.get("User-Ana", "s1") is None


def test_affinity_evicts_the_oldest_entry_when_full():
    cache = AffinityCache(max_entries=2)
    for index in range(3):
        cache.put("a", f"s{index}", f"m{index}")
    assert cache.get("a", "s0") is None
    assert cache.get("a", "s2") == "m2"


async def _audit(event) -> None:  # noqa: ANN001
    return None


def build(models, loads=None):
    """models: name -> (tier, capabilities)"""
    service = CatalogService(MemoryCatalogStore(), _audit)
    offers = [WorkerOffer("w1", name, "ollama", True, True) for name in models]
    catalog = ModelCatalog(service, MemoryWorkerDirectory(offers))
    state = dict(loads or {})

    async def setup():
        for name, (tier, caps) in models.items():
            await service.announce(name, "ollama")
            await service.save_profile(
                ModelProfile(
                    model=name, updated_by="x", tier=tier, capabilities={c: True for c in caps}, vram_gb={"ollama": 4.0}
                ),
                actor="admin",
            )
            await service.set_state(name, ModelState.AVAILABLE, actor="admin", reason="t")

    asyncio.run(setup())

    async def load():
        return state

    decisions = MemoryDecisionStore()
    return AutoRouter(catalog, service, load, decisions), decisions, state


def resolve(router, text, email="User-Ana", session=None, **params):
    messages = [{"role": "user", "content": text}]
    return asyncio.run(router.resolve(email, session, messages, params))


def test_resolve_sends_a_simple_question_to_the_small_model_and_a_hard_one_to_the_big_model():
    router, decisions, _ = build({"small": (1, ()), "big": (4, ())})
    assert resolve(router, SIMPLE).model == "small"
    hard = resolve(router, HARD)
    assert hard.model == "big" and hard.tier == 4 and not hard.downgraded
    assert [(d.model, d.tier, d.downgraded) for d in decisions.decisions] == [("small", 1, False), ("big", 4, False)]


def test_resolve_reports_a_downgrade_in_the_decision_log():
    router, decisions, _ = build({"small": (1, ())})
    assert resolve(router, HARD).downgraded
    assert decisions.decisions[0].downgraded is True


def test_resolve_keeps_the_model_of_a_session_while_it_fits():
    router, _, loads = build({"small": (1, ()), "big": (4, ())})
    assert resolve(router, HARD, session="s").model == "big"
    assert resolve(router, SIMPLE, session="s").model == "big"
    assert resolve(router, SIMPLE, session="other").model == "small"
    assert resolve(router, SIMPLE, email="user-bob", session="s").model == "small"


def test_resolve_drops_the_pinned_model_when_it_lacks_a_needed_capability():
    router, _, _ = build({"text": (1, ()), "seeing": (2, ("vision",))})
    assert resolve(router, SIMPLE, session="s").model == "text"
    image = [{"role": "user", "content": [{"type": "image_url", "image_url": {"url": "x"}}]}]
    assert asyncio.run(router.resolve("User-Ana", "s", image, {})).model == "seeing"


def test_resolve_returns_nothing_without_a_model():
    router, decisions, _ = build({})
    assert resolve(router, SIMPLE) is None
    assert decisions.decisions == []


def test_resolve_avoids_a_busy_model_of_the_same_tier():
    router, _, loads = build({"a": (1, ()), "b": (1, ())})
    loads["a"] = (1, 1)
    assert resolve(router, SIMPLE).model == "b"





def rewrite(router, data, email="User-Ana"):
    return asyncio.run(rewrite_request(router, email, data))


def test_rewrite_replaces_auto_and_keeps_the_requested_name_for_the_weight():
    router, _, _ = build({"small": (1, ()), "big": (4, ())})
    data = rewrite(router, {"model": "auto", "messages": [{"role": "user", "content": SIMPLE}]})
    assert data["model"] == "small"
    assert data["metadata"][REQUESTED_MODEL_KEY] == "auto"
    assert routed_headers(data) == {"x-pleiades-routed-model": "small"}


def test_rewrite_reads_the_session_header_in_any_case():
    router, _, _ = build({"small": (1, ()), "big": (4, ())})
    headers = {"X-Pleiades-Session-Id": "abc"}
    first = rewrite(
        router,
        {"model": "auto", "messages": [{"role": "user", "content": HARD}], "proxy_server_request": {"headers": headers}},
    )
    again = rewrite(
        router, {"model": "auto", "messages": [{"role": "user", "content": SIMPLE}], "metadata": {"headers": headers}}
    )
    assert first["model"] == again["model"] == "big"


def test_rewrite_reads_tools_from_the_request_body():
    router, _, _ = build({"text": (1, ()), "agent": (2, ("tools",))})
    data = rewrite(router, {"model": "auto", "messages": [{"role": "user", "content": SIMPLE}], "tools": [{"x": 1}]})
    assert data["model"] == "agent"


def test_rewrite_fails_with_404_when_no_model_is_available():
    router, _, _ = build({})
    with pytest.raises(AutoUnavailable) as caught:
        rewrite(router, {"model": "auto", "messages": [{"role": "user", "content": SIMPLE}]})
    assert (caught.value.status, caught.value.code) == (404, "model_not_available")


def test_rewrite_fails_with_503_when_the_choice_breaks():
    router, _, _ = build({"a": (1, ())})

    async def broken():
        raise RuntimeError("database down")

    router._load = broken
    with pytest.raises(AutoUnavailable) as caught:
        rewrite(router, {"model": "auto", "messages": [{"role": "user", "content": SIMPLE}]})
    assert caught.value.status == 503


def test_no_header_without_a_routed_model():
    assert routed_headers({"metadata": {}}) is None
    assert ROUTED_KEY == "pleiades_routed_model"


def test_choose_never_picks_an_ocr_model_unless_the_request_asks_for_ocr():
    models = [cand("reader", 1, caps={"ocr", "vision"}), cand("chat", 3, caps={"vision"})]
    assert choose(1, Needs(), models).candidate.model == "chat"
    assert choose(1, Needs(vision=True), models).candidate.model == "chat"
    assert choose(1, Needs(), [models[0]]) is None
    assert choose(1, Needs(ocr=True), models).candidate.model == "reader"


# --- Backend_Models as candidates (17.1, 17.2, 17.3, 17.6) ---


class _NoClient:
    async def aclose(self) -> None:
        return None


def build_with_backends(models, instances, kinds=None, states=None):
    """models: name -> (tier, caps); instances: name -> [limit, ...]; kinds: name -> kind."""
    from server.backends.dispatcher import BackendDispatcher, MemoryModelLocator
    from server.backends.registry import BackendRegistry, MemoryBackendStore

    service = CatalogService(MemoryCatalogStore(), _audit)
    catalog = ModelCatalog(service, MemoryWorkerDirectory([]))
    registry = BackendRegistry(MemoryBackendStore(), seal=lambda k: k.encode(), open_=lambda b: b.decode())
    located = {}

    async def setup():
        backend = await registry.create_backend("supplier", "tester")
        for name, (tier, caps) in models.items():
            await service.announce(name, "vllm")
            await service.save_profile(
                ModelProfile(
                    model=name, updated_by="x", tier=tier, capabilities={c: True for c in caps}, vram_gb={"vllm": 4.0}
                ),
                actor="admin",
            )
            state = (states or {}).get(name, ModelState.AVAILABLE)
            await service.set_state(name, state, actor="admin", reason="t")
            ids = []
            for limit in instances[name]:
                ids.append((await registry.add_instance(backend.id, (kinds or {}).get(name, "chat"), "https://x.test", limit, None)).id)
            located[name] = ids

    asyncio.run(setup())
    dispatcher = BackendDispatcher(
        registry, MemoryModelLocator(located), client_factory=lambda url, key: _NoClient()
    )

    async def load():
        return {}

    router = AutoRouter(catalog, service, load, MemoryDecisionStore(), backends=dispatcher)
    return router, dispatcher, located


def test_backend_model_is_a_candidate_with_profile_tier_capacity_and_load():
    router, dispatcher, located = build_with_backends(
        {"remote": (3, ("tools",))}, {"remote": [2, 3]}
    )
    asyncio.run(dispatcher.offers())  # creates the slots
    assert dispatcher._slots[located["remote"][0]].limiter.try_acquire()
    (found,) = asyncio.run(router.candidates())
    assert (found.model, found.tier, found.capacity, found.load) == ("remote", 3, 5, 1)
    assert found.capabilities == frozenset({"tools"})
    assert resolve(router, SIMPLE).model == "remote"


def test_backend_model_not_approved_or_with_an_open_circuit_is_not_a_candidate():
    router, dispatcher, located = build_with_backends(
        {"pending": (1, ()), "down": (1, ())},
        {"pending": [1], "down": [1]},
        states={"pending": ModelState.PENDING_APPROVAL},
    )
    asyncio.run(dispatcher.offers())
    breaker = dispatcher._slots[located["down"][0]].breaker
    for _ in range(10):
        breaker.record_failure()
    assert asyncio.run(router.candidates()) == []
    assert resolve(router, SIMPLE) is None


def test_ocr_backend_model_stays_out_of_chat_choices():
    router, _, _ = build_with_backends({"reader": (1, ())}, {"reader": [1]}, kinds={"reader": "ocr"})
    (found,) = asyncio.run(router.candidates())
    assert "ocr" in found.capabilities
    assert resolve(router, SIMPLE) is None
