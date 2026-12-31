"""Worker CLI for the gateway: state files, commands, announcement and job streaming."""
import asyncio
import json
import os
from datetime import datetime, timedelta, timezone
import stat
import sys

import httpx
import pytest

from cli import commands, state
from cli.agent import Agent, RuntimeSettings, announce, websocket_url
from runtimes import ollama as ollama_module
from runtimes.base import Chunk, RuntimeStreamError
from runtimes.ollama import OllamaRuntime

TOKEN = "pld_wk_" + "x" * 20


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("PLEIADES_WORKER_HOME", str(tmp_path / "state"))
    return tmp_path / "state"


def test_websocket_url():
    assert websocket_url("http://host:4001/") == "ws://host:4001/pleiades/worker/ws"
    assert websocket_url("https://host") == "wss://host/pleiades/worker/ws"


def test_token_file_is_private():
    state.save_token(TOKEN)
    assert state.load_token() == TOKEN
    if os.name != "nt":
        assert stat.S_IMODE((state.state_dir() / state.TOKEN_FILE).stat().st_mode) == 0o600
    else:
        import subprocess

        acl = subprocess.run(["icacls", str(state.state_dir() / state.TOKEN_FILE)], capture_output=True, text=True).stdout
        assert os.environ["USERNAME"] in acl
        assert "Everyone" not in acl and "BUILTIN\\Users" not in acl


def test_register_status_pause_unregister(monkeypatch, capsys):
    calls = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append((request.url.path, request.headers.get("authorization")))
        if request.url.path.endswith("/register"):
            body = json.loads(request.content)
            assert body["name"] == "box" and body["code"] == "pld_rc_abc"
            return httpx.Response(201, json={"worker_id": "w1", "name": "box", "token": TOKEN})
        if request.url.path.endswith("/pause"):
            now = datetime.now(timezone.utc)
            return httpx.Response(200, json={"paused_until": (now + timedelta(hours=1)).isoformat(), "duration_seconds": 3600, "server_time": now.isoformat()})
        if request.url.path.endswith("/resume"):
            return httpx.Response(200, json={"ended": True})
        return httpx.Response(200, json={"revoked": True})

    monkeypatch.setattr(commands, "_http", lambda server_url, timeout=20: httpx.Client(transport=httpx.MockTransport(handler)))
    assert commands.main(["register", "--server", "http://s:4001", "--code", "pld_rc_abc", "--name", "box"]) == 0
    assert state.load_token() == TOKEN and state.load_config()["worker_id"] == "w1"
    assert commands.main(["register", "--server", "http://s:4001", "--code", "pld_rc_abc"]) == 1  # already registered
    assert commands.main(["pause", "--for", "1h"]) == 0 and state.load_pause().duration_seconds == 3600
    assert commands.main(["resume"]) == 0 and state.load_pause() is None
    assert commands.main(["status"]) == 0
    assert "not running" in capsys.readouterr().out
    assert commands.main(["unregister"]) == 0
    assert calls[-1] == ("/pleiades/worker/unregister", f"Bearer {TOKEN}")
    assert state.load_token() is None and state.load_config() == {}


def test_register_default_name_is_machine_name(monkeypatch):
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.update(json.loads(request.content))
        return httpx.Response(201, json={"worker_id": "w1", "name": seen["name"], "token": TOKEN})

    monkeypatch.setattr(commands, "_http", lambda server_url, timeout=20: httpx.Client(transport=httpx.MockTransport(handler)))
    monkeypatch.setattr(commands.socket, "gethostname", lambda: "my-machine")
    assert commands.main(["register", "--server", "http://s:4001", "--code", "pld_rc_abc"]) == 0
    assert seen["name"] == "my-machine"


def test_register_reads_the_code_from_pleiades_code(monkeypatch):
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen.update(json.loads(request.content))
        return httpx.Response(201, json={"worker_id": "w1", "name": seen["name"], "token": TOKEN})

    monkeypatch.setattr(commands, "_http", lambda server_url, timeout=20: httpx.Client(transport=httpx.MockTransport(handler)))
    monkeypatch.setenv("PLEIADES_CODE", "pld_rc_env")
    assert commands.main(["register", "--server", "http://s:4001"]) == 0
    assert seen["code"] == "pld_rc_env"


def test_uninstall_removes_service_and_state_without_printing_secrets(monkeypatch, capsys, home):
    state.save_token(TOKEN)
    state.save_config({"server_url": "http://s:4001", "worker_id": "w1"})
    monkeypatch.setattr(commands, "_remove_service", lambda: "service removed")
    assert commands.main(["uninstall"]) == 0
    out = capsys.readouterr()
    assert TOKEN not in out.out + out.err
    assert not home.exists()


def test_uninstall_keep_state_leaves_the_registration(monkeypatch, capsys):
    state.save_token(TOKEN)
    monkeypatch.setattr(commands, "_remove_service", lambda: "service removed")
    assert commands.main(["uninstall", "--keep-state"]) == 0
    assert state.load_token() == TOKEN


class FakeRegistry:
    def __init__(self, models):
        self._models = models

    def active_runtimes(self):
        return [type("R", (), {"name": n})() for n in self._models]

    def models_for(self, name):
        return self._models[name]


def test_announce_strict_skips_unsafe_runtime_and_warn_only_keeps_it():
    registry = FakeRegistry({"ollama": ["a"], "vllm": ["b"]})
    security = {"runtimes": {"ollama": {"ok": True, "issues": []}, "vllm": {"ok": False, "issues": ["vllm_no_api_key"]}}}
    strict = announce(RuntimeSettings(mode="strict"), registry, security)
    assert [m["name"] for m in strict] == ["a"]
    loose = announce(RuntimeSettings(mode="warn_only", max_concurrency=3), registry, security)
    assert [(m["name"], m["max_concurrency"]) for m in loose] == [("a", 3), ("b", 3)]
    only = announce(RuntimeSettings(mode="warn_only", models=("b",)), registry, security)
    assert [m["name"] for m in only] == ["b"]


def test_per_model_concurrency_is_announced_and_parsed(monkeypatch):
    monkeypatch.setenv("PLEIADES_MODEL_CONCURRENCY", "b=4, bad=x, zero=0, c:1=2")
    settings = RuntimeSettings.from_env({"max_concurrency": 2})
    assert settings.model_concurrency == {"b": 4, "c:1": 2}
    registry = FakeRegistry({"ollama": ["a"], "vllm": ["b"]})
    security = {"runtimes": {"ollama": {"ok": True}, "vllm": {"ok": True}}}
    assert [(m["name"], m["max_concurrency"]) for m in announce(settings, registry, security)] == [("a", 2), ("b", 4)]
    assert settings.total_capacity(["a", "b"]) == 4


def test_assign_respects_per_model_limit():
    settings = RuntimeSettings(max_concurrency=1, model_concurrency={"m": 2, "n": 1})
    agent = Agent("https://s:4001", TOKEN, "box", settings)
    agent._announced = {"m": "ollama", "n": "ollama"}
    agent.policy = {k: {"model": k, "state": "available"} for k in ("m", "n")}
    agent._registry = type("Reg", (), {"resolve": lambda self, model: FakeAdapter([Chunk(finish_reason="stop")])})()
    ws = FakeWs()

    async def scenario():
        async def block(*args, **kwargs):
            await asyncio.sleep(10)

        agent._generate = block  # keep the jobs running
        await agent._assign(ws, {"job_id": "j1", "model": "n", "messages": []})
        await agent._assign(ws, {"job_id": "j2", "model": "n", "messages": []})  # over the limit of n
        await agent._assign(ws, {"job_id": "j3", "model": "m", "messages": []})  # second slot, allowed for m
        await agent._assign(ws, {"job_id": "j4", "model": "m", "messages": []})  # total capacity of 2 reached
        await agent._cancel_jobs()

    asyncio.run(scenario())
    assert [(s["job_id"], s["code"]) for s in ws.sent] == [("j2", "worker_busy"), ("j4", "worker_busy")]


class FakeWs:
    def __init__(self):
        self.sent = []

    async def send(self, raw):
        self.sent.append(json.loads(raw))


class FakeAdapter:
    name = "ollama"

    def __init__(self, events, error=None):
        self.events, self.error = events, error

    async def stream_chat(self, request):
        for event in self.events:
            yield event
        if self.error:
            raise self.error


def _agent():
    agent = Agent("https://s:4001", TOKEN, "box", RuntimeSettings())
    agent._announced = {"m": "ollama"}
    return agent


def test_generate_sends_chunks_then_done():
    agent, ws = _agent(), FakeWs()
    events = [
        Chunk(reasoning="think"),
        Chunk(content="Hel"),
        Chunk(content="lo"),
        Chunk(finish_reason="stop", usage={"prompt_tokens": 3, "completion_tokens": 2}),
    ]
    asyncio.run(agent._generate(ws, FakeAdapter(events), "j1", "m", [], {}, 5))
    assert [(s["type"], s.get("seq")) for s in ws.sent] == [("chunk", 0), ("chunk", 1), ("chunk", 2), ("done", None)]
    assert ws.sent[0]["reasoning"] == "think" and ws.sent[1]["delta"] == "Hel"
    assert "reasoning" not in ws.sent[1] and "reasoning_delta" not in ws.sent[0]
    assert ws.sent[-1]["usage"] == {"prompt_tokens": 3, "completion_tokens": 2}


def test_generate_reports_runtime_error():
    agent, ws = _agent(), FakeWs()
    asyncio.run(agent._generate(ws, FakeAdapter([], RuntimeStreamError("runtime_timeout", True)), "j1", "m", [], {}, 5))
    assert ws.sent == [{"type": "error", "job_id": "j1", "code": "runtime_timeout", "message": "The runtime failed.", "retryable": True}]


def test_assign_without_policy_is_refused():
    agent, ws = _agent(), FakeWs()
    asyncio.run(agent._assign(ws, {"job_id": "j1", "model": "m", "messages": []}))
    assert ws.sent[0]["code"] == "no_policy" and ws.sent[0]["retryable"] is True


def test_assign_of_unavailable_model_is_refused():
    agent, ws = _agent(), FakeWs()
    agent.policy = {"m": {"model": "m", "state": "disabled"}}
    asyncio.run(agent._assign(ws, {"job_id": "j1", "model": "m", "messages": []}))
    assert ws.sent[0]["code"] == "model_not_available"


def test_ollama_stream_parses_chat_lines(monkeypatch):
    lines = [
        {"message": {"content": "", "thinking": "hm"}, "done": False},
        {"message": {"content": "Hi"}, "done": False},
        {"message": {"content": ""}, "done": True, "done_reason": "stop", "prompt_eval_count": 4, "eval_count": 1},
    ]
    sent = {}

    def handler(request: httpx.Request) -> httpx.Response:
        sent.update(json.loads(request.content))
        return httpx.Response(200, content="\n".join(json.dumps(x) for x in lines).encode())

    real = httpx.AsyncClient
    monkeypatch.setattr(ollama_module.httpx, "AsyncClient", lambda **kw: real(transport=httpx.MockTransport(handler), **kw))

    async def collect():
        return [e async for e in OllamaRuntime().astream_chat("m", [{"role": "user", "content": "x"}], {"max_tokens": 7, "temperature": 0.1})]

    events = asyncio.run(collect())
    assert sent["options"] == {"temperature": 0.1, "num_predict": 7, "num_gpu": 999} and sent["stream"] is True
    assert [e.reasoning_delta for e in events][0] == "hm" and events[1].delta == "Hi"
    assert events[-1].finish_reason == "stop" and events[-1].usage == {"prompt_tokens": 4, "completion_tokens": 1}
