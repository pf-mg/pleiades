"""A resumed job continues from the output already generated (Requirements 14.2 and 14.3)."""

import asyncio
import json

import httpx
import pytest

from cli.agent import Agent, RuntimeSettings
from runtimes import ollama as ollama_module
from runtimes import vllm as vllm_module
from runtimes.base import StreamEvent
from runtimes.ollama import OllamaRuntime
from runtimes.vllm import VllmRuntime

TOKEN = "pld_wk_" + "x" * 20
USER = [{"role": "user", "content": "x"}]


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("PLEIADES_WORKER_HOME", str(tmp_path / "state"))


class FakeWs:
    def __init__(self):
        self.sent = []

    async def send(self, raw):
        self.sent.append(json.loads(raw))


class RecordingAdapter:
    name = "ollama"

    def __init__(self):
        self.calls = []

    async def astream_chat(self, model, messages, params, timeout=0, prefix=""):
        self.calls.append({"messages": messages, "params": params, "prefix": prefix})
        yield StreamEvent(delta="more")
        yield StreamEvent(finish_reason="stop", usage={"prompt_tokens": 9, "completion_tokens": 1})


def _agent(adapter):
    agent = Agent("http://s:4001", TOKEN, "box", RuntimeSettings())
    agent._announced = {"m": "ollama"}
    agent.policy = {"m": {"model": "m", "state": "available"}}

    class Registry:
        def resolve(self, model):
            return adapter

    agent._registry = Registry()
    return agent


def test_resumed_assign_continues_the_prefix_with_the_next_seq_and_a_smaller_budget():
    adapter, ws = RecordingAdapter(), FakeWs()
    agent = _agent(adapter)

    async def scenario():
        await agent._assign(
            ws,
            {
                "job_id": "j1",
                "model": "m",
                "messages": USER,
                "params": {"max_tokens": 10},
                "resume": {"text": "Hello wor", "reasoning": "", "next_seq": 5, "chunks": 4},
            },
        )
        await asyncio.gather(*agent._jobs.values())

    asyncio.run(scenario())
    assert adapter.calls == [{"messages": USER, "params": {"max_tokens": 6}, "prefix": "Hello wor"}]
    assert [(m["type"], m.get("seq")) for m in ws.sent] == [("chunk", 5), ("done", None)]


def test_assign_without_resume_starts_at_zero_with_no_prefix():
    adapter, ws = RecordingAdapter(), FakeWs()
    agent = _agent(adapter)

    async def scenario():
        await agent._assign(ws, {"job_id": "j1", "model": "m", "messages": USER, "params": {}})
        await asyncio.gather(*agent._jobs.values())

    asyncio.run(scenario())
    assert adapter.calls[0]["prefix"] == "" and ws.sent[0]["seq"] == 0


def test_ollama_sends_the_prefix_as_the_last_assistant_message(monkeypatch):
    sent = {}

    def handler(request: httpx.Request) -> httpx.Response:
        sent.update(json.loads(request.content))
        return httpx.Response(200, content=json.dumps({"message": {"content": "d"}, "done": True}).encode())

    real = httpx.AsyncClient
    monkeypatch.setattr(ollama_module.httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(handler), **kw))

    async def collect():
        return [e async for e in OllamaRuntime().astream_chat("m", USER, {}, prefix="Hello wor")]

    asyncio.run(collect())
    assert sent["messages"] == [*USER, {"role": "assistant", "content": "Hello wor"}]


def test_vllm_continues_the_final_message(monkeypatch):
    sent = {}

    def handler(request: httpx.Request) -> httpx.Response:
        sent.update(json.loads(request.content))
        return httpx.Response(200, content=b"data: [DONE]\n\n")

    real = httpx.AsyncClient
    monkeypatch.setattr(vllm_module.httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(handler), **kw))

    async def collect(prefix):
        return [e async for e in VllmRuntime("http://127.0.0.1:8001", "k").astream_chat("m", USER, {}, prefix=prefix)]

    asyncio.run(collect("Hello wor"))
    assert sent["messages"][-1] == {"role": "assistant", "content": "Hello wor"}
    assert sent["continue_final_message"] is True and sent["add_generation_prompt"] is False

    sent.clear()
    asyncio.run(collect(""))
    assert sent["messages"] == USER and "continue_final_message" not in sent
