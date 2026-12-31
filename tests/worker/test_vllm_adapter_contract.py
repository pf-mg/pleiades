"""VllmRuntime satisfies the RuntimeAdapter contract against a fake server."""
import asyncio
import socket
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "worker"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import pytest  # noqa: E402
from runtimes.base import Chunk, RuntimeAdapter  # noqa: E402
from runtimes.vllm import VllmRuntime, VllmRuntimeError  # noqa: E402
from fakes import FakeVllmServer  # noqa: E402


def _closed_url() -> str:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return f"http://127.0.0.1:{s.getsockname()[1]}"


def test_vllm_is_a_detected_runtime_adapter():
    rt = VllmRuntime(_closed_url(), api_key="")
    assert isinstance(rt, RuntimeAdapter)
    assert rt.managed is False
    assert "chat" in rt.capabilities()


def test_discover_catalog_and_memory():
    with FakeVllmServer(models=["qwen"]) as srv:
        rt = VllmRuntime(srv.base_url, api_key="")
        info = asyncio.run(rt.discover())
        assert info is not None and info.name == "vllm" and info.kind == "detected"
        entries = asyncio.run(rt.catalog())
        assert [(e.name, e.loaded) for e in entries] == [("qwen", True)]
        assert asyncio.run(rt.memory()) == {}
        asyncio.run(rt.load("qwen", None))
        with pytest.raises(VllmRuntimeError):
            asyncio.run(rt.load("absent", None))


def test_discover_returns_none_when_server_is_down():
    assert asyncio.run(VllmRuntime(_closed_url(), api_key="").discover()) is None


def test_unload_drops_only_the_managed_record():
    rt = VllmRuntime(_closed_url(), api_key="")
    rt.set_managed("m", "http://127.0.0.1:1", "k")
    asyncio.run(rt.unload("m"))
    assert rt.managed_models == []


def test_stream_chat_maps_events_to_chunks():
    rt = VllmRuntime(_closed_url(), api_key="")

    async def fake_stream(model, messages, params, timeout=600, prefix=""):
        from runtimes.base import StreamEvent
        yield StreamEvent(delta="a", reasoning_delta="r")
        yield StreamEvent(finish_reason="stop", usage={"prompt_tokens": 1, "completion_tokens": 2})

    rt.astream_chat = fake_stream

    async def run():
        return [c async for c in rt.stream_chat({"model": "m", "messages": [], "params": {}})]

    chunks = asyncio.run(run())
    assert chunks[0] == Chunk(content="a", reasoning="r")
    assert chunks[1].finish_reason == "stop" and chunks[1].usage["completion_tokens"] == 2
