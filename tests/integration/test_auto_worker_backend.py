"""Auto between a Worker model and a backend model, and the gate on a model-based classifier.

Requirements 17.1, 17.4, 17.5, 18.5, 18.6. The backend side is a real ``BackendDispatcher`` over the fake backend
server, the Worker side a catalog snapshot with one online worker. The request goes through ``rewrite_request``, the
function the gateway hook calls.
"""

from __future__ import annotations

import asyncio

from server.backends.dispatcher import BackendDispatcher, DispatcherSettings, MemoryModelLocator
from server.backends.registry import BackendRegistry, MemoryBackendStore
from server.governance.catalog import CatalogService, MemoryCatalogStore, ModelProfile, ModelState
from server.governance.model_catalog import MemoryWorkerDirectory, ModelCatalog, WorkerOffer
from server.provider.auto import AutoSettings, report_shows_advantage, score_text, select_scorer
from server.provider.auto_router import AutoRouter, MemoryDecisionStore, REQUESTED_MODEL_KEY, ROUTED_KEY, rewrite_request, routed_headers
from tests.server.fixtures.fake_backend import FakeBackend

SIMPLE = "what is the capital of france"
HARD = "step by step, think through and compare and contrast the architecture of a distributed database"
IMAGE = [{"type": "text", "text": SIMPLE}, {"type": "image_url", "image_url": {"url": "data:image/png;base64,AAAA"}}]


async def _audit(event) -> None:  # noqa: ANN001
    return None


async def _world(fb: FakeBackend, *, worker_caps=(), backend_caps=(), worker_tier=1, backend_tier=3, limit=2):
    service = CatalogService(MemoryCatalogStore(), _audit)
    directory = MemoryWorkerDirectory()
    catalog = ModelCatalog(service, directory)
    registry = BackendRegistry(MemoryBackendStore(), seal=lambda k: k.encode(), open_=lambda b: b.decode())
    backend = await registry.create_backend("supplier", "tester")
    instance = await registry.add_instance(backend.id, "chat", fb.base_url, limit, None)
    dispatcher = BackendDispatcher(
        registry,
        MemoryModelLocator({"big-backend": [instance.id]}),
        settings=DispatcherSettings(failures=3, window_seconds=60, probe_seconds=0.01),
    )
    catalog.attach_backends(dispatcher)
    for name, tier, caps, runtime in (
        ("small-worker", worker_tier, worker_caps, "ollama"),
        ("big-backend", backend_tier, backend_caps, "vllm"),
    ):
        await service.announce(name, runtime)
        await service.save_profile(
            ModelProfile(model=name, updated_by="x", tier=tier, vram_gb={runtime: 4.0}, capabilities={c: True for c in caps}),
            actor="admin",
        )
        await service.set_state(name, ModelState.AVAILABLE, actor="admin", reason="t")
    directory.set_offers([WorkerOffer("w1", "small-worker", "ollama", True, True)])

    async def load():
        return {}

    decisions = MemoryDecisionStore()
    router = AutoRouter(catalog, service, load, decisions, backends=dispatcher)
    return router, catalog, dispatcher, decisions


def _run(coro_factory):
    async def scenario():
        with FakeBackend() as fb:
            return await coro_factory(fb)

    return asyncio.run(scenario())


def test_backend_model_is_listed_and_routable_with_the_worker_model():
    async def go(fb):
        router, catalog, dispatcher, _ = await _world(fb)
        snapshot = await catalog.snapshot()
        assert {i.id for i in snapshot.cluster} == {"small-worker", "big-backend"}
        assert {m["model_name"] for m in snapshot.router_models()} == {"auto", "small-worker", "big-backend"}
        assert {m["id"] for m in (await catalog.list_response("u"))["data"]} == {"auto", "small-worker", "big-backend"}
        await dispatcher.aclose()

    _run(go)


def test_simple_request_goes_to_the_worker_and_a_hard_one_to_the_backend():
    async def go(fb):
        router, _, dispatcher, decisions = await _world(fb)
        simple = await rewrite_request(router, "u", {"model": "auto", "messages": [{"role": "user", "content": SIMPLE}]})
        hard = await rewrite_request(router, "u", {"model": "auto", "messages": [{"role": "user", "content": HARD}]})
        assert simple["model"] == "small-worker"
        assert hard["model"] == "big-backend"
        assert hard["metadata"][REQUESTED_MODEL_KEY] == "auto" and hard["metadata"][ROUTED_KEY] == "big-backend"
        assert routed_headers(hard) == {"x-pleiades-routed-model": "big-backend"}
        assert [d.model for d in decisions.decisions] == ["small-worker", "big-backend"]
        await dispatcher.aclose()

    _run(go)


def test_vision_request_goes_only_to_the_model_with_vision():
    async def go(fb):
        for caps_worker, caps_backend, expected in (((), ("vision",), "big-backend"), (("vision",), (), "small-worker")):
            router, _, dispatcher, _ = await _world(fb, worker_caps=caps_worker, backend_caps=caps_backend)
            data = await rewrite_request(router, "u", {"model": "auto", "messages": [{"role": "user", "content": IMAGE}]})
            assert data["model"] == expected
            await dispatcher.aclose()

    _run(go)


def test_tools_request_goes_only_to_the_model_with_tools():
    async def go(fb):
        router, _, dispatcher, _ = await _world(fb, backend_caps=("tools",))
        data = await rewrite_request(
            router, "u", {"model": "auto", "messages": [{"role": "user", "content": SIMPLE}], "tools": [{"type": "function"}]}
        )
        assert data["model"] == "big-backend"
        await dispatcher.aclose()

    _run(go)


def test_backend_candidate_carries_the_concurrency_limit_as_capacity():
    async def go(fb):
        router, _, dispatcher, _ = await _world(fb, limit=3)
        by_model = {c.model: c for c in await router.candidates()}
        assert (by_model["big-backend"].capacity, by_model["big-backend"].load) == (3, 0)
        assert by_model["small-worker"].capacity == 1
        await dispatcher.aclose()

    _run(go)


# --- gate on a model-based classifier (18.5, 18.6) ---


def test_keyword_classifier_is_the_default_and_a_model_is_off_without_config():
    settings = AutoSettings.from_env({})
    assert settings.model_classifier == ""
    never = lambda text: (4, 1.0)  # noqa: E731
    wins = {"labels": 10, "classifier": 0.5, "model_classifier": 0.9}
    assert select_scorer(settings, wins, never) is score_text
    assert select_scorer(settings, None, never) is score_text


def test_a_configured_model_classifier_needs_a_report_advantage():
    settings = AutoSettings.from_env({"PLEIADES_AUTO_MODEL_CLASSIFIER": "judge"})
    scorer = lambda text: (4, 1.0)  # noqa: E731
    assert select_scorer(settings, None, scorer) is score_text
    assert select_scorer(settings, {"labels": 0, "classifier": 0.0, "model_classifier": 1.0}, scorer) is score_text
    assert select_scorer(settings, {"labels": 10, "classifier": 0.7, "model_classifier": 0.7}, scorer) is score_text
    assert select_scorer(settings, {"labels": 10, "classifier": 0.7, "model_classifier": 0.6}, scorer) is score_text
    assert select_scorer(settings, {"labels": 10, "classifier": 0.7}, scorer) is score_text
    assert select_scorer(settings, {"labels": 10, "classifier": 0.5, "model_classifier": 0.8}, scorer) is scorer
    assert select_scorer(settings, {"labels": 10, "classifier": 0.5, "model_classifier": 0.8}, None) is score_text
    assert report_shows_advantage({"labels": 10, "classifier": 0.5, "model_classifier": 0.8})


def test_classification_past_the_time_limit_uses_the_default_tier():
    from server.provider.auto import classify
    import time

    def slow(text):
        time.sleep(0.5)
        return 4, 1.0

    result = asyncio.run(classify([{"role": "user", "content": SIMPLE}], None, AutoSettings(classify_ms=20, default_tier=3), slow))
    assert result.tier == 3 and result.timed_out
