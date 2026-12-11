"""Catalog sync and the per-user model list (Requirements 6.7, 12.3, 26.1, 27.3, 28.3)."""

from __future__ import annotations

import asyncio
from dataclasses import replace

from starlette.applications import Starlette
from starlette.responses import JSONResponse
from starlette.routing import Route
from starlette.testclient import TestClient

from server.auth.key_status import AuthError
from server.governance.catalog import CatalogService, MemoryCatalogStore, ModelProfile, ModelState
from server.governance.model_catalog import (
    MemoryWorkerDirectory,
    ModelCatalog,
    ModelsRouteMiddleware,
    WorkerOffer,
    gateway_router_updater,
    merge_router_list,
)


def run(coro):
    return asyncio.run(coro)


async def _audit(event) -> None:  # noqa: ANN001
    return None


def offer(model: str, *, worker="w1", healthy=True, secure=True, owner=None, sharing="shared") -> WorkerOffer:
    return WorkerOffer(worker, model, "ollama", healthy, secure, owner, sharing)


def make(offers, states=None, router=None, can_use=None):
    service = CatalogService(MemoryCatalogStore(), _audit)
    directory = MemoryWorkerDirectory(offers)
    pushed: list[list[dict]] = []

    def updater(wanted):
        pushed.append(wanted)
        return True

    kwargs = {"can_use": can_use} if can_use else {}
    catalog = ModelCatalog(service, directory, router_updater=updater, **kwargs)

    async def setup():
        for model, state in (states or {}).items():
            await service.announce(model, "ollama")
            if state is not ModelState.PENDING_APPROVAL:
                await service.set_state(model, state, actor="admin", reason="test")

    run(setup())
    return service, directory, catalog, pushed


def ids(items):
    return [i["id"] for i in items]


def test_auto_comes_first_and_only_available_models_with_a_healthy_secure_worker_are_listed():
    _, _, catalog, _ = make(
        [offer("a"), offer("b", healthy=False), offer("c", secure=False), offer("d"), offer("e")],
        {
            "a": ModelState.AVAILABLE,
            "b": ModelState.AVAILABLE,
            "c": ModelState.AVAILABLE,
            "d": ModelState.PENDING_APPROVAL,
            "e": ModelState.BLOCKED,
        },
    )
    assert ids(run(catalog.list_for("u-user"))) == ["auto", "a"]


def test_each_item_carries_the_multiplier():
    service, _, catalog, _ = make([offer("a"), offer("b")], {"a": ModelState.AVAILABLE, "b": ModelState.AVAILABLE})
    run(service.save_profile(ModelProfile(model="a", updated_by="x", multiplier=2.5), actor="admin"))
    items = {i["id"]: i for i in run(catalog.list_for("u-user"))}
    assert items["auto"]["pleiades"]["multiplier"] == 1
    assert items["a"]["pleiades"]["multiplier"] == 2.5
    assert items["b"]["pleiades"]["multiplier"] == 1
    assert items["a"]["object"] == "model"


def test_own_gpu_models_are_listed_only_to_the_owner_after_the_cluster_models():
    _, _, catalog, _ = make(
        [offer("a", worker="w1"), offer("a", worker="w2", owner="Own-user", sharing="private"), offer("l", worker="w2", owner="own-user", sharing="private")],
        {"a": ModelState.AVAILABLE, "l": ModelState.LOCAL_ONLY},
    )
    owner = run(catalog.list_for("own-user"))
    assert ids(owner) == ["auto", "a", "minha-gpu/a", "minha-gpu/l"]
    assert [i["pleiades"]["multiplier"] for i in owner if i["id"].startswith("minha-gpu/")] == [0, 0]
    assert ids(run(catalog.list_for("other-user"))) == ["auto", "a"]


def test_private_worker_does_not_serve_the_cluster_and_unhealthy_own_worker_is_not_listed():
    _, directory, catalog, _ = make(
        [offer("a", owner="o-user", sharing="private")], {"a": ModelState.AVAILABLE}
    )
    assert ids(run(catalog.list_for("x-user"))) == ["auto"]
    assert ids(run(catalog.list_for("o-user"))) == ["auto", "minha-gpu/a"]
    directory.set_offers([offer("a", owner="o-user", sharing="private", healthy=False)])
    assert ids(run(catalog.list_for("o-user"))) == ["auto"]


def test_user_access_filter_applies_to_cluster_and_own_models():
    _, _, catalog, _ = make(
        [offer("a"), offer("b")],
        {"a": ModelState.AVAILABLE, "b": ModelState.AVAILABLE},
        can_use=lambda email, model: model != "b",
    )
    assert ids(run(catalog.list_for("u-user"))) == ["auto", "a"]


def test_state_change_applies_to_the_next_list_and_pushes_to_the_router():
    service, _, catalog, pushed = make([offer("a")], {"a": ModelState.PENDING_APPROVAL})
    assert ids(run(catalog.list_for("u-user"))) == ["auto"]
    run(service.set_state("a", ModelState.AVAILABLE, actor="admin"))
    assert ids(run(catalog.list_for("u-user"))) == ["auto", "a"]
    names = [e["model_name"] for e in pushed[-1]]
    assert names == ["auto", "a"]
    assert pushed[-1][1]["litellm_params"]["model"] == "pleiades/a"
    assert all(e["litellm_params"]["num_retries"] == 0 for e in pushed[-1])
    run(service.set_state("a", ModelState.UNAVAILABLE, actor="admin", reason="maintenance"))
    assert [e["model_name"] for e in pushed[-1]] == ["auto"]


def test_alias_is_the_public_name_and_a_colliding_alias_is_skipped():
    service, _, catalog, _ = make([offer("a"), offer("b")], {"a": ModelState.AVAILABLE, "b": ModelState.AVAILABLE})
    models = service._store._models  # noqa: SLF001
    for name in ("a", "b"):
        models[name] = replace(models[name], alias="fast")
    assert ids(run(catalog.list_for("u-user"))) == ["auto", "fast"]


class FakeRouter:
    def __init__(self, entries):
        self.model_list = entries
        self.calls = 0

    def set_model_list(self, entries):
        self.calls += 1
        self.model_list = list(entries)


def test_router_updater_keeps_foreign_entries_and_is_idempotent():
    external = {"model_name": "ext", "litellm_params": {"model": "openai/x"}}
    router = FakeRouter([external])
    update = gateway_router_updater(lambda: router)
    _, _, catalog, _ = make([offer("a")], {"a": ModelState.AVAILABLE})
    wanted = run(catalog.snapshot()).router_models()
    assert update(wanted) is True
    assert router.model_list[0] == external
    assert [e["model_name"] for e in router.model_list] == ["ext", "auto", "a"]
    assert update(wanted) is True
    assert router.calls == 1
    assert update([]) is True
    assert router.model_list == [external]


def test_router_updater_waits_for_the_router():
    assert gateway_router_updater(lambda: None)([]) is False


def test_merge_router_list_drops_only_managed_entries():
    managed = {"model_name": "old", "model_info": {"pleiades_managed": True}}
    foreign = {"model_name": "ext"}
    assert merge_router_list([managed, foreign], [{"model_name": "new"}]) == [foreign, {"model_name": "new"}]


def test_models_route_authenticates_and_answers_the_user_list():
    _, _, catalog, _ = make([offer("a", owner="o-user", sharing="shared")], {"a": ModelState.AVAILABLE})

    async def authenticate(request, key):  # noqa: ANN001
        if key == "bad":
            raise AuthError("invalid_token")
        return type("T", (), {"user_email": "o-user", "user_id": "o-user"})()

    async def fallback(request):  # noqa: ANN001
        return JSONResponse({"from": "gateway"})

    app = Starlette(routes=[Route("/v1/models", fallback), Route("/v1/other", fallback)])
    app.add_middleware(ModelsRouteMiddleware, catalog=catalog, authenticate=authenticate)
    client = TestClient(app)
    body = client.get("/v1/models", headers={"authorization": "Bearer ok"}).json()
    assert body["object"] == "list"
    assert ids(body["data"]) == ["auto", "a", "minha-gpu/a"]
    assert ids(client.get("/models", headers={"authorization": "Bearer ok"}).json()["data"]) == ["auto", "a", "minha-gpu/a"]
    denied = client.get("/v1/models", headers={"authorization": "bad"})
    assert denied.status_code == 401
    assert denied.json()["error"] == "invalid_token"
    assert client.get("/v1/other").json() == {"from": "gateway"}


def test_request_for_a_model_announced_a_moment_ago_syncs_the_router_first_and_keeps_the_body():
    from server.governance.model_catalog import ModelReadyMiddleware

    _, directory, catalog, pushed = make([], {"a": ModelState.AVAILABLE})
    run(catalog.sync())
    assert "a" not in catalog._offered
    directory.set_offers([offer("a")])  # the worker reconnected, the router has not been told yet

    async def chat(request):
        return JSONResponse({"model": (await request.json())["model"], "routed": "a" in catalog._offered})

    app = Starlette(routes=[Route("/v1/chat/completions", chat, methods=["POST"])])
    app.add_middleware(ModelReadyMiddleware, catalog=catalog)
    with TestClient(app) as client:
        body = client.post("/v1/chat/completions", json={"model": "a", "stream": True}).json()
        assert body == {"model": "a", "routed": True}
        syncs = len(pushed)
        client.post("/v1/chat/completions", json={"model": "unknown"})
        client.post("/v1/chat/completions", json={"model": "unknown"})
        assert len(pushed) <= syncs + 1  # names that do not exist are throttled
