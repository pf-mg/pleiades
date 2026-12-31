"""Tests of server/backends/sync.py (requirements 14.3, 14.4, 14.6, 14.7, 14.8)."""
from __future__ import annotations

import asyncio

import httpx
from hypothesis import given, settings, strategies as st

from server.backends.aliases import DEFAULT_ALIAS_DENY
from server.backends.client import BackendClient, BackendError
from server.backends.registry import BackendRegistry, MemoryBackendStore
from server.backends.sync import BackendSync, MemoryBackendModelStore
from server.governance.catalog import CatalogService, MemoryCatalogStore, ModelState
from tests.server.fixtures.fake_backend import MODEL_IDS, FakeBackend


class Listing:
    """A mutable ``/models`` answer served through an httpx mock transport."""

    def __init__(self, items: list[dict], status: int = 200) -> None:
        self.items, self.status, self.calls = items, status, 0

    def factory(self, instance, key) -> BackendClient:
        def handler(request: httpx.Request) -> httpx.Response:
            self.calls += 1
            return httpx.Response(self.status, json={"data": self.items})

        return BackendClient(instance.base_url, key, transport=httpx.MockTransport(handler))


async def _setup(listing: Listing, **kw):
    registry = BackendRegistry(MemoryBackendStore(), seal=lambda k: k.encode(), open_=lambda b: b.decode())
    backend = await registry.create_backend("org", "admin")
    instance = await registry.add_instance(backend.id, "chat", "http://backend.test/v1", 2)
    catalog = CatalogService(MemoryCatalogStore())
    models = MemoryBackendModelStore()
    sync = BackendSync(registry, models, catalog, client_factory=listing.factory, **kw)
    return sync, instance, catalog, models


def run(coro):
    return asyncio.run(coro)


def test_new_models_become_pending_with_context_and_aliases_are_skipped() -> None:
    async def go():
        listing = Listing([
            {"id": "alpha-7b", "max_model_len": 8192},
            {"id": "default", "max_model_len": 8192},
            {"id": "gpt-4o"},
        ])
        sync, inst, catalog, models = await _setup(listing)
        result = await sync.sync_instance(inst.id)
        assert result.added == ("alpha-7b",)
        assert await models.list_models(inst.id) == {"alpha-7b": 8192}
        assert await catalog.state_of("alpha-7b") is ModelState.PENDING_APPROVAL
        assert (await catalog.get_profile("alpha-7b")).context_window == 8192
        assert await catalog.get(("default")) is None

    run(go())


def test_disappeared_model_is_removed_and_sync_is_idempotent() -> None:
    async def go():
        retired: list[str] = []

        async def on_removed(name: str) -> None:
            retired.append(name)

        listing = Listing([{"id": "a-1"}, {"id": "b-2"}])
        sync, inst, _, models = await _setup(listing, on_removed=on_removed)
        await sync.sync_instance(inst.id)
        again = await sync.sync_instance(inst.id)
        assert again.added == () and again.removed == () and set(again.kept) == {"a-1", "b-2"}
        listing.items = [{"id": "b-2"}]
        result = await sync.sync_instance(inst.id)
        assert result.removed == ("a-1",) and retired == ["a-1"]
        assert set(await models.list_models(inst.id)) == {"b-2"}

    run(go())


def test_failed_read_keeps_models() -> None:
    async def go():
        listing = Listing([{"id": "a-1"}])
        sync, inst, _, models = await _setup(listing)
        await sync.sync_instance(inst.id)
        listing.status = 500
        result = await sync.sync_instance(inst.id)
        assert not result.ok
        assert set(await models.list_models(inst.id)) == {"a-1"}

    run(go())


def test_resync_only_on_404() -> None:
    async def go():
        listing = Listing([{"id": "a-1"}])
        sync, inst, _, models = await _setup(listing)
        assert await sync.resync_on_not_found(inst.id, BackendError("x", 500)) is None
        assert listing.calls == 0
        listing.items = [{"id": "c-3"}]
        result = await sync.resync_on_not_found(inst.id, BackendError("x", 404))
        assert result is not None and result.added == ("c-3",)
        assert listing.calls == 1

    run(go())


def test_concurrent_syncs_share_one_run() -> None:
    async def go():
        listing = Listing([{"id": "a-1"}])
        sync, inst, _, _ = await _setup(listing)
        await asyncio.gather(sync.sync_instance(inst.id), sync.sync_instance(inst.id))
        assert listing.calls == 1

    run(go())


def test_against_fake_backend() -> None:
    async def go(base_url: str):
        registry = BackendRegistry(MemoryBackendStore(), seal=lambda k: k.encode(), open_=lambda b: b.decode())
        backend = await registry.create_backend("org", "admin")
        inst = await registry.add_instance(backend.id, "chat", base_url, 1)
        models = MemoryBackendModelStore()
        sync = BackendSync(registry, models, CatalogService(MemoryCatalogStore()))
        result = await sync.sync_instance(inst.id)
        assert set(result.added) == set(MODEL_IDS)

    with FakeBackend() as fb:
        run(go(fb.base_url))


_ids = st.lists(st.from_regex(r"[a-z][a-z0-9-]{0,10}", fullmatch=True), max_size=8, unique=True)


@settings(max_examples=40, deadline=None)
@given(first=_ids, second=_ids)
def test_published_equals_filtered_listing(first: list[str], second: list[str]) -> None:
    """**Validates: Requirements 14.4, 14.5, 14.6**"""
    from server.backends.aliases import filter_published

    async def go():
        listing = Listing([{"id": i} for i in first])
        sync, inst, _, models = await _setup(listing)
        await sync.sync_instance(inst.id)
        listing.items = [{"id": i} for i in second]
        await sync.sync_instance(inst.id)
        await sync.sync_instance(inst.id)
        assert set(await models.list_models(inst.id)) == set(filter_published(listing.items, DEFAULT_ALIAS_DENY))

    run(go())


def test_ocr_instance_models_get_the_ocr_capability_and_input_limit() -> None:
    async def go():
        listing = Listing([{"id": "reader-1", "max_model_len": 4096}])
        registry = BackendRegistry(MemoryBackendStore(), seal=lambda k: k.encode(), open_=lambda b: b.decode())
        backend = await registry.create_backend("org", "admin")
        inst = await registry.add_instance(backend.id, "ocr", "http://backend.test/v1", 2)
        catalog = CatalogService(MemoryCatalogStore())
        sync = BackendSync(registry, MemoryBackendModelStore(), catalog, client_factory=listing.factory)
        await sync.sync_instance(inst.id)
        assert (await catalog.get("reader-1")).max_input_tokens == 4096
        assert (await catalog.get_profile("reader-1")).capabilities == {"ocr": True}

    run(go())