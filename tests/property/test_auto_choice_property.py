"""The Auto model picks the smallest adequate model.

``choose`` equals a reference: the lowest tier at or above the required one that has the capabilities (a model
with free capacity first), or, with no candidate, the nearest tier below, with ``downgraded`` true. In a
session the model changes only when the previous one is no longer available.

"""

from __future__ import annotations

import asyncio

from hypothesis import given, settings, strategies as st

from server.governance.catalog import CatalogService, MemoryCatalogStore, ModelProfile, ModelState
from server.governance.model_catalog import MemoryWorkerDirectory, ModelCatalog, WorkerOffer
from server.provider.auto import Needs
from server.provider.auto_router import AutoRouter, Candidate, MemoryDecisionStore, choose

CAPS = ["vision", "tools"]


@st.composite
def candidate_lists(draw):
    n = draw(st.integers(0, 8))
    out = []
    for i in range(n):
        capacity = draw(st.integers(1, 4))
        out.append(
            Candidate(
                model=f"m{i}",
                public=f"m{i}",
                tier=draw(st.integers(1, 4)),
                capabilities=frozenset(draw(st.lists(st.sampled_from(CAPS), unique=True))),
                capacity=capacity,
                load=draw(st.integers(0, capacity + 2)),
            )
        )
    return out


needs_st = st.builds(Needs, vision=st.booleans(), tools=st.booleans())


def reference(tier, needs, candidates):
    required = set(needs.capabilities())
    fit = [c for c in candidates if required <= set(c.capabilities)]
    adequate = [c for c in fit if c.tier >= tier]
    if adequate:
        free = [c for c in adequate if c.load < c.capacity] or adequate
        lowest = min(c.tier for c in free)
        group = [c for c in free if c.tier == lowest]
        best = min(group, key=lambda c: (c.load / c.capacity, c.model))
        return best.model, False
    below = [c for c in fit if c.tier < tier]
    if not below:
        return None
    nearest = max(c.tier for c in below)
    group = [c for c in below if c.tier == nearest]
    group = [c for c in group if c.load < c.capacity] or group
    best = min(group, key=lambda c: (c.load / c.capacity, c.model))
    return best.model, True


@settings(max_examples=100, deadline=None)
@given(tier=st.integers(1, 4), needs=needs_st, candidates=candidate_lists())
def test_choose_equals_the_reference_model(tier, needs, candidates):
    result = choose(tier, needs, candidates)
    expected = reference(tier, needs, candidates)
    if expected is None:
        assert result is None
    else:
        assert result is not None
        assert (result.candidate.model, result.downgraded) == expected
        required = set(needs.capabilities())
        assert required <= set(result.candidate.capabilities)


async def _audit(event) -> None:  # noqa: ANN001
    return None


MODELS = {"a": 1, "b": 2, "c": 3, "d": 4}


@settings(max_examples=100, deadline=None)
@given(
    steps=st.lists(st.sets(st.sampled_from(sorted(MODELS)), min_size=1), min_size=1, max_size=6),
    tier_text=st.sampled_from(["what is the capital of france", "step by step, think through and compare and contrast the architecture of a distributed database"]),
)
def test_session_model_changes_only_when_the_previous_one_is_unavailable(steps, tier_text):
    async def scenario():
        service = CatalogService(MemoryCatalogStore(), _audit)
        directory = MemoryWorkerDirectory()
        catalog = ModelCatalog(service, directory)
        for name, tier in MODELS.items():
            await service.announce(name, "ollama")
            await service.save_profile(
                ModelProfile(model=name, updated_by="x", tier=tier, vram_gb={"ollama": 4.0}), actor="admin"
            )
            await service.set_state(name, ModelState.AVAILABLE, actor="admin", reason="t")

        async def load():
            return {}

        router = AutoRouter(catalog, service, load, MemoryDecisionStore())
        previous = None
        for available in steps:
            directory.set_offers([WorkerOffer("w1", m, "ollama", True, True) for m in sorted(available)])
            resolution = await router.resolve("user", "session-1", [{"role": "user", "content": tier_text}], {})
            assert resolution is not None
            assert resolution.model in available
            if previous is not None and previous in available:
                assert resolution.model == previous
            previous = resolution.model

    asyncio.run(scenario())


# --- Worker and backend candidates together (17.1, 17.3, 17.4, 17.5, 17.6, 19.3) ---

from server.backends.dispatcher import BackendOffer


class _Offers:
    def __init__(self, offers):
        self._offers = offers

    async def offers(self):
        return self._offers


@st.composite
def pools(draw):
    workers = draw(st.lists(st.tuples(st.integers(1, 4), st.sets(st.sampled_from(CAPS))), max_size=3))
    backends = draw(
        st.lists(
            st.tuples(
                st.integers(1, 4),
                st.sets(st.sampled_from(CAPS)),
                st.sampled_from(["chat", "ocr"]),
                st.integers(1, 4),
                st.integers(0, 6),
                st.booleans(),  # available: an unavailable instance yields no offer
            ),
            max_size=4,
        )
    )
    return workers, backends


@settings(max_examples=60, deadline=None)
@given(pool=pools(), tier_text=st.sampled_from(["what is the capital of france", "step by step, think through and compare and contrast the architecture of a distributed database"]))
def test_auto_chooses_among_worker_and_backend_models(pool, tier_text):
    workers, backends = pool

    async def scenario():
        service = CatalogService(MemoryCatalogStore(), _audit)
        directory = MemoryWorkerDirectory()
        catalog = ModelCatalog(service, directory)
        offers_w, offers_b, spec = [], [], {}
        for i, (tier, caps) in enumerate(workers):
            name = f"w{i}"
            await service.announce(name, "ollama")
            await service.save_profile(
                ModelProfile(model=name, updated_by="x", tier=tier, vram_gb={"ollama": 4.0}, capabilities={c: True for c in caps}),
                actor="admin",
            )
            await service.set_state(name, ModelState.AVAILABLE, actor="admin", reason="t")
            offers_w.append(WorkerOffer("w1", name, "ollama", True, True))
            spec[name] = (tier, frozenset(caps), "worker")
        for i, (tier, caps, kind, limit, in_flight, available) in enumerate(backends):
            name = f"b{i}"
            await service.announce(name, "vllm")
            await service.save_profile(
                ModelProfile(model=name, updated_by="x", tier=tier, capabilities={c: True for c in caps}, vram_gb={"vllm": 4.0}),
                actor="admin",
            )
            await service.set_state(name, ModelState.AVAILABLE, actor="admin", reason="t")
            if available:
                offers_b.append(BackendOffer(name, frozenset({kind}), limit, in_flight))
                spec[name] = (tier, frozenset(caps) | ({"ocr"} if kind == "ocr" else frozenset()), "backend")
        directory.set_offers(offers_w)

        async def load():
            return {}

        router = AutoRouter(catalog, service, load, MemoryDecisionStore(), backends=_Offers(offers_b))
        candidates = await router.candidates()
        by_model = {c.model: c for c in candidates}
        # An unavailable instance contributes nothing; every offered model carries its profile data.
        assert set(by_model) <= set(spec)
        for c in candidates:
            if spec[c.model][2] == "backend":
                offer = next(o for o in offers_b if o.model == c.model)
                assert (c.capacity, c.load) == (offer.capacity, offer.in_flight)
                assert c.pressure == offer.in_flight / offer.capacity
        assert {m for m in spec if spec[m][2] == "backend"} <= set(by_model)

        resolution = await router.resolve("user", None, [{"role": "user", "content": tier_text}], {})
        if resolution is None:
            return
        picked = by_model[resolution.model]
        assert "ocr" not in picked.capabilities  # Auto never picks an OCR-only model for a chat request
        assert picked.model in spec
        adequate_free = [c for c in candidates if "ocr" not in c.capabilities and c.tier >= resolution.tier and c.free]
        if adequate_free and not resolution.downgraded:
            assert picked.tier >= resolution.tier
            if picked.free:
                assert picked.tier == min(c.tier for c in adequate_free)

    asyncio.run(scenario())

