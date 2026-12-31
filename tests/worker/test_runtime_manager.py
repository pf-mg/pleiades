import asyncio

from runtimes.base import Chunk, ModelMemory, RuntimeAdapter, RuntimeInfo
from runtimes.manager import RuntimeManager


class FakeAdapter:
    def __init__(self, name, managed, info=None, error=False):
        self.name, self.managed, self._info, self._error = name, managed, info, error

    async def discover(self):
        if self._error:
            raise ConnectionError("down")
        return self._info

    async def catalog(self):
        return []

    async def load(self, model, plan):
        return None

    async def unload(self, model):
        return None

    async def memory(self):
        return {}

    async def stream_chat(self, request):
        yield Chunk(content="a", reasoning="b")

    def capabilities(self):
        return frozenset({"chat"})


def test_adapter_satisfies_contract_and_chunk_separates_reasoning():
    assert isinstance(FakeAdapter("x", False), RuntimeAdapter)
    chunk = Chunk(content="hi", reasoning="think")
    assert (chunk.content, chunk.reasoning) == ("hi", "think")
    assert ModelMemory(vram_bytes=1, offloaded_bytes=2).offloaded_bytes == 2


def test_manager_reports_only_responding_runtimes_with_kind():
    adapters = [
        FakeAdapter("llamacpp", True, RuntimeInfo("llamacpp", "b1", backend="cuda")),
        FakeAdapter("ollama", False, RuntimeInfo("ollama", "0.5")),
        FakeAdapter("vllm", False, None),
        FakeAdapter("broken", False, error=True),
    ]
    manager = RuntimeManager(adapters)
    asyncio.run(manager.discover())
    hello = {r["name"]: r for r in manager.hello_runtimes()}
    assert set(hello) == {"llamacpp", "ollama"}
    assert hello["llamacpp"]["kind"] == "managed" and hello["llamacpp"]["backend"] == "cuda"
    assert hello["ollama"]["kind"] == "detected" and hello["ollama"]["status"] == "available"
    assert manager.adapter("vllm") is None
    assert [a.name for a in manager.active()] == ["llamacpp", "ollama"]
