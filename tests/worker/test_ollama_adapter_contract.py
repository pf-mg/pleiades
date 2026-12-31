"""Ollama as a detected RuntimeAdapter: discovery, catalog from /api/tags and /api/ps, guarded unload, num_gpu 999."""

import asyncio

import pytest
from test_ollama_gpu_only import GIB, FakeOllama

from runtimes.base import RuntimeAdapter
from runtimes.ollama import GPU_LAYERS, OllamaRuntime

USER = [{"role": "user", "content": "x"}]


def test_adapter_satisfies_the_contract_and_is_detected():
    adapter = OllamaRuntime()
    assert isinstance(adapter, RuntimeAdapter)
    assert adapter.managed is False
    assert "reasoning" in adapter.capabilities()


def test_discover_reports_a_detected_runtime_or_none_when_down():
    with FakeOllama(tags={"a": GIB}) as server:
        info = asyncio.run(OllamaRuntime(server.url).discover())
    assert info is not None and info.kind == "detected" and info.name == "ollama"
    assert asyncio.run(OllamaRuntime("http://127.0.0.1:9", timeout=1).discover()) is None


def test_catalog_and_memory_come_from_tags_and_ps():
    loaded = [{"name": "a", "size": 100, "size_vram": 60}]
    with FakeOllama(tags={"a": 100, "b": 50}, loaded=loaded) as server:
        adapter = OllamaRuntime(server.url)
        catalog = {e.name: e for e in asyncio.run(adapter.catalog())}
        memory = asyncio.run(adapter.memory())
    assert catalog["a"].loaded and catalog["a"].memory.offloaded_bytes == 40 and catalog["a"].size_bytes == 100
    assert not catalog["b"].loaded and catalog["b"].memory is None
    assert memory == {"a": memory["a"]} and memory["a"].vram_bytes == 60


def _unload(adapter, model):
    async def scenario():
        await adapter.unload(model)

    asyncio.run(scenario())


def test_unload_refuses_a_model_the_worker_did_not_load():
    with FakeOllama(tags={"a": 100}, loaded=[{"name": "a", "size": 100, "size_vram": 100}]) as server:
        with pytest.raises(PermissionError):
            _unload(OllamaRuntime(server.url), "a")
        assert server.unloads() == []


def test_unload_allows_foreign_model_when_owner_enabled_and_idle_limit_passed():
    with FakeOllama(tags={"a": 100}, loaded=[{"name": "a", "size": 100, "size_vram": 100}]) as server:
        _unload(OllamaRuntime(server.url, owner_unload_enabled=True, owner_idle_limit_seconds=0), "a")
        assert server.unloads() == ["a"]
    with FakeOllama(tags={"a": 100}, loaded=[{"name": "a", "size": 100, "size_vram": 100}]) as server:
        with pytest.raises(PermissionError):
            _unload(OllamaRuntime(server.url, owner_unload_enabled=True, owner_idle_limit_seconds=3600), "a")


def test_unload_allows_a_model_the_worker_loaded():
    with FakeOllama(tags={"a": 100}) as server:
        adapter = OllamaRuntime(server.url)

        async def scenario():
            await adapter.load("a", None)
            server.loaded = [{"name": "a", "size": 100, "size_vram": 100}]
            await adapter.unload("a")

        asyncio.run(scenario())
        assert server.unloads() == ["a"] and "a" not in adapter.own_loaded


def test_stream_chat_yields_chunks_with_num_gpu_999():
    with FakeOllama(tags={"m": GIB}) as server:
        adapter = OllamaRuntime(server.url)

        async def scenario():
            return [c async for c in adapter.stream_chat({"model": "m", "messages": USER, "params": {}})]

        chunks = asyncio.run(scenario())
    assert "".join(c.content for c in chunks) == "hello" and chunks[-1].finish_reason == "stop"
    chat = next(r["body"] for r in server.requests if r["path"] == "/api/chat")
    assert chat["options"]["num_gpu"] == GPU_LAYERS == 999
