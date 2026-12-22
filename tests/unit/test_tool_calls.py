"""Tool calls travel from Ollama through the worker protocol to the OpenAI-style gateway answer."""

from __future__ import annotations

import asyncio
import json

import httpx
import pytest

from runtimes import ollama as ollama_module  # noqa: E402
from runtimes.base import RuntimeStreamError  # noqa: E402
from runtimes.ollama import OllamaRuntime, to_ollama_messages  # noqa: E402
from server.workers import protocol as proto  # noqa: E402

TOOL = {"type": "function", "function": {"name": "get_time", "parameters": {"type": "object", "properties": {}}}}


def _ollama(monkeypatch, lines: list[dict], seen: list[dict]) -> OllamaRuntime:
    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(json.loads(request.content))
        return httpx.Response(200, content="\n".join(json.dumps(line) for line in lines).encode())

    real = httpx.AsyncClient
    monkeypatch.setattr(ollama_module.httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(handler), **kw))
    return OllamaRuntime()


def _collect(runtime: OllamaRuntime, params: dict, messages: list[dict] | None = None) -> list:
    async def run():
        return [e async for e in runtime.astream_chat("m", messages or [{"role": "user", "content": "x"}], params)]

    return asyncio.run(run())


def test_ollama_receives_tools_and_returns_tool_calls(monkeypatch):
    seen: list[dict] = []
    lines = [
        {"message": {"thinking": "hm"}, "done": False},
        {"message": {"tool_calls": [{"function": {"name": "get_time", "arguments": {"tz": "UTC"}}}]}, "done": False},
        {"message": {"content": ""}, "done": True, "done_reason": "stop", "prompt_eval_count": 5, "eval_count": 3},
    ]
    events = _collect(_ollama(monkeypatch, lines, seen), {"tools": [TOOL]})
    assert seen[0]["tools"] == [TOOL]
    calls = [c for e in events for c in e.tool_calls]
    assert calls == [
        {"index": 0, "id": "call_0", "type": "function", "function": {"name": "get_time", "arguments": '{"tz": "UTC"}'}}
    ]
    assert events[-1].finish_reason == "tool_calls"


def test_ollama_without_tools_keeps_stop_and_sends_no_tools(monkeypatch):
    seen: list[dict] = []
    events = _collect(_ollama(monkeypatch, [{"message": {"content": "oi"}, "done": True}], seen), {})
    assert "tools" not in seen[0]
    assert events[-1].finish_reason == "stop"


def test_ollama_error_body_reports_context_exceeded(monkeypatch):
    runtime = _ollama(monkeypatch, [{"error": "the prompt is longer than the context length"}], [])
    with pytest.raises(RuntimeStreamError) as caught:
        _collect(runtime, {})
    assert caught.value.code == "runtime_context_exceeded" and not caught.value.retryable


def test_openai_history_becomes_ollama_history():
    history = [
        {"role": "assistant", "content": "", "tool_calls": [{"id": "c1", "type": "function", "function": {"name": "get_time", "arguments": '{"a": 1}'}}]},
        {"role": "tool", "tool_call_id": "c1", "content": "12:00"},
    ]
    out = to_ollama_messages(history)
    assert out[0]["tool_calls"] == [{"function": {"name": "get_time", "arguments": {"a": 1}}}]
    assert out[1] == {"role": "tool", "content": "12:00", "tool_name": "get_time"}


def test_protocol_accepts_tool_calls_and_rejects_bad_ones():
    call = {"index": 0, "id": "c", "type": "function", "function": {"name": "f", "arguments": "{}"}}
    event = proto.parse_job_event({"type": "chunk", "job_id": "j", "seq": 0, "tool_calls": [call]}, "w")
    assert event.data["tool_calls"] == [call]
    for bad in ("x", [{"function": {"name": "", "arguments": "{}"}}], [{"function": {"name": "f", "arguments": {}}}]):
        with pytest.raises(proto.ProtocolError):
            proto.parse_job_event({"type": "chunk", "job_id": "j", "seq": 0, "tool_calls": bad}, "w")


def test_provider_streams_and_completes_with_tool_calls():
    pytest.importorskip("litellm", reason="gateway package not installed in this environment")
    from litellm.types.utils import ModelResponse

    from server.provider.broker import Delta, Finished
    from server.provider.provider import PleiadesProvider

    class Scripted(PleiadesProvider):
        def _pieces(self, *args, **kwargs):
            call = {"index": 0, "id": "c", "type": "function", "function": {"name": "f", "arguments": "{}"}}

            async def gen():
                yield Delta("", "think")
                yield Delta("", "", (call,))
                yield Finished("tool_calls", 3, 2)

            return gen()

    params = {"optional_params": {}, "litellm_params": {"metadata": {"user_api_key_user_id": "u@x"}}}
    msgs = [{"role": "user", "content": "x"}]

    async def run():
        chunks = [c async for c in Scripted().astreaming("m", msgs, **params)]
        response = await Scripted().acompletion("m", msgs, model_response=ModelResponse(), **params)
        return chunks, response

    chunks, response = asyncio.run(run())
    streamed = [c.choices[0].delta.tool_calls for c in chunks if not isinstance(c, dict) and c.choices[0].delta.tool_calls]
    assert streamed[0][0].function.name == "f"
    assert chunks[-1]["finish_reason"] == "tool_calls"
    message = response.choices[0].message
    assert message.tool_calls[0].function.name == "f" and response.choices[0].finish_reason == "tool_calls"
