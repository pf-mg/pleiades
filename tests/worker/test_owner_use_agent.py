"""Owner-use sequences of the agent against a fake Ollama and a fake clock (spec worker-ollama-runtime-tuning).

The fake Ollama keeps one model resident, like ``OLLAMA_MAX_LOADED_MODELS=1``: loading a model evicts the others.
A request without ``keep_alive`` leaves the model for as long as ``OLLAMA_KEEP_ALIVE=-1`` says, and ``keep_alive`` 0 unloads.
"""

import asyncio
import json
import logging
import threading
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from cli import agent as agent_module
from cli import state
from cli.agent import Agent, RuntimeSettings
from cli.owner_use import OWNER_IDLE_SECONDS, POLL_SECONDS
from cli.pause import PauseRecord
from runtimes.ollama import OllamaRuntime
from runtimes.registry import RuntimeRegistry

GIB = 1024**3
TOKEN = "pld_wk_" + "x" * 20
USER = [{"role": "user", "content": "x"}]
FAR = "2318-01-01T00:00:00Z"  # what /api/ps reports with OLLAMA_KEEP_ALIVE=-1


class FakeOllama:
    def __init__(self, loaded=(), vram_fraction=1.0, max_loaded=1):
        self.sizes = {"chat": 8 * GIB, "embed": 1 * GIB}
        self.loaded = {name: FAR for name in loaded}
        self.vram_fraction = vram_fraction
        self.max_loaded = max_loaded
        self.requests: list[dict] = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def _reply(self, payload):
                data = json.dumps(payload).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                outer.requests.append({"path": self.path, "body": None})
                models = []
                for name, expires in outer.loaded.items():
                    size = outer.sizes[name]
                    fraction = outer.vram_fraction if name == "chat" else 1.0
                    models.append({"name": name, "size": size, "size_vram": int(size * fraction), "expires_at": expires})
                self._reply({"models": models})

            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers.get("Content-Length") or 0)) or b"{}")
                outer.requests.append({"path": self.path, "body": body})
                model = body.get("model")
                if body.get("keep_alive") == 0:
                    outer.loaded.pop(model, None)
                else:
                    outer.load(model)
                self._reply({"model": model, "done": True})

        self._httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)

    def load(self, name):
        if name not in self.loaded:
            while len(self.loaded) >= self.max_loaded:
                self.loaded.pop(next(iter(self.loaded)))
            self.loaded[name] = FAR

    @property
    def url(self):
        return f"http://127.0.0.1:{self._httpd.server_address[1]}"

    def __enter__(self):
        self._thread.start()
        return self

    def __exit__(self, *exc):
        self._httpd.shutdown()
        self._httpd.server_close()
        self._thread.join(timeout=5)

    def unloads(self):
        return [r["body"]["model"] for r in self.requests if r["body"] and r["body"].get("keep_alive") == 0]

    def keep_alives(self):
        return [r["body"]["keep_alive"] for r in self.requests if r["body"] and "keep_alive" in r["body"]]


class FakeWs:
    def __init__(self):
        self.sent: list[dict] = []

    async def send(self, raw):
        self.sent.append(json.loads(raw))


class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("PLEIADES_WORKER_HOME", str(tmp_path / "state"))
    monkeypatch.setattr(agent_module, "CONTROL_POLL_SECONDS", 0.01)
    monkeypatch.setattr(agent_module, "gpu_utilization", lambda: (0.0,))
    monkeypatch.setattr(agent_module, "gpu_memory_gb", lambda: None)


def make_agent(server, clock, allocation=("chat",), opt_in=True):
    # Unloading the Owner's models is opt-in (Requirement 3.3): the settings and the adapter both carry the switch.
    adapter = OllamaRuntime(server.url, owner_unload_enabled=opt_in)
    agent = Agent("https://s:4001", TOKEN, "box", RuntimeSettings(ollama_url=server.url, runtime="ollama", owner_unload=opt_in))
    agent._registry = RuntimeRegistry({"ollama": adapter}, mode="ollama")
    agent._announced = {"chat": "ollama"}
    agent.policy = {"chat": {"model": "chat", "state": "available"}}
    agent._allocation = set(allocation)
    agent._model_fit = {"type": "model_fit", "usable_gb": 10, "models": [{"model": "chat", "required_gb": 8}]}
    agent._clock = clock
    return agent


def poll(agent, clock, seconds=0.0):
    clock.now += seconds
    asyncio.run(agent._owner_poll())


def idle_until_limit(agent, clock):
    """Poll every ``POLL_SECONDS`` until just before the limit, then once at the limit."""
    elapsed = 0
    while elapsed + POLL_SECONDS < OWNER_IDLE_SECONDS:
        poll(agent, clock, POLL_SECONDS)
        elapsed += POLL_SECONDS
    return elapsed


def ready_capacity(agent):
    async def scenario():
        ws = FakeWs()
        task = asyncio.create_task(agent._control(ws))
        await asyncio.sleep(0.1)
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        return ws.sent[-1]

    return asyncio.run(scenario())


def test_owner_loads_embedding_then_idle_limit_restores_the_chat_model():
    clock = Clock()
    with FakeOllama(loaded=["chat"]) as server:
        agent = make_agent(server, clock)
        poll(agent, clock)  # chat is resident: restore set = chat
        assert agent._owner_use is False
        assert ready_capacity(agent) == {"type": "ready", "capacity": 1, "paused": False}

        server.load("embed")  # the Owner switches Ollama to the embedding model; chat is evicted
        poll(agent, clock, POLL_SECONDS)
        assert agent._owner_use is True
        assert ready_capacity(agent) == {"type": "ready", "capacity": 0, "paused": False}
        assert agent._owner_status["models"] == ["embed"]

        idle_until_limit(agent, clock)
        assert set(server.loaded) == {"embed"} and server.unloads() == []  # still inside the limit
        poll(agent, clock, POLL_SECONDS)  # the limit is reached
        assert set(server.loaded) == {"chat"}
        assert server.unloads() == ["embed"]
        assert agent._swapping is False

        poll(agent, clock, POLL_SECONDS)
        assert agent._owner_use is False and agent._owner_status is None
        assert ready_capacity(agent) == {"type": "ready", "capacity": 1, "paused": False}
    assert server.keep_alives() == [0]  # the only keep_alive the worker sent is the allowed unload


def test_the_owners_models_stay_loaded_unless_the_owner_opted_in():
    clock = Clock()
    with FakeOllama(loaded=["chat"]) as server:
        agent = make_agent(server, clock, opt_in=False)
        poll(agent, clock)
        server.load("embed")
        poll(agent, clock, POLL_SECONDS)
        poll(agent, clock, OWNER_IDLE_SECONDS * 2)  # far beyond the idle limit
        poll(agent, clock, POLL_SECONDS)
        assert set(server.loaded) == {"embed"} and server.unloads() == []
        assert agent._owner_use is True  # the Owner still has the GPU: capacity stays 0
    assert RuntimeSettings().owner_unload is False


def test_owner_activity_before_the_limit_means_no_unload():
    clock = Clock()
    with FakeOllama(loaded=["chat"]) as server:
        agent = make_agent(server, clock)
        poll(agent, clock)
        server.load("embed")
        poll(agent, clock, POLL_SECONDS)
        idle_until_limit(agent, clock)
        server.loaded["embed"] = "2318-01-02T00:00:00Z"  # the Owner's client refreshed the keep-alive
        poll(agent, clock, POLL_SECONDS)  # would have been the limit
        poll(agent, clock, 60)
        assert set(server.loaded) == {"embed"} and server.unloads() == []
        assert agent._owner_use is True


def test_gpu_activity_without_a_pleiades_job_counts_as_owner_activity(monkeypatch):
    clock = Clock()
    with FakeOllama(loaded=["chat"]) as server:
        agent = make_agent(server, clock)
        poll(agent, clock)
        server.load("embed")
        poll(agent, clock, POLL_SECONDS)
        monkeypatch.setattr(agent_module, "gpu_utilization", lambda: (40.0,))
        poll(agent, clock, OWNER_IDLE_SECONDS)  # busy GPU at the limit: activity, not idle
        poll(agent, clock, 60)
        assert server.unloads() == []


def test_pause_never_unloads_even_after_the_limit():
    clock = Clock()
    now = datetime.now(timezone.utc)
    state.store_pause(PauseRecord(now + timedelta(hours=1), 3600, 0.0))
    with FakeOllama(loaded=["chat"]) as server:
        agent = make_agent(server, clock)
        poll(agent, clock)
        server.load("embed")
        poll(agent, clock, POLL_SECONDS)
        poll(agent, clock, OWNER_IDLE_SECONDS + 60)
        assert set(server.loaded) == {"embed"} and server.unloads() == []
        assert ready_capacity(agent) == {"type": "ready", "capacity": 0, "paused": True}
    assert server.keep_alives() == []


def test_restore_refused_as_offloaded_logs_one_warning_and_sends_no_error(caplog):
    clock = Clock()
    with FakeOllama(loaded=["chat"], vram_fraction=0.5) as server:
        agent = make_agent(server, clock)
        poll(agent, clock)
        server.load("embed")
        poll(agent, clock, POLL_SECONDS)
        idle_until_limit(agent, clock)
        caplog.set_level(logging.WARNING, logger="pleiades.worker")
        poll(agent, clock, POLL_SECONDS)
        assert server.loaded == {}  # embed unloaded, the offloaded chat model unloaded again
        assert server.unloads() == ["embed", "chat"]
        warnings = [r for r in caplog.records if r.levelno == logging.WARNING and r.getMessage().startswith("swap:")]
        assert len(warnings) == 1 and "chat" in warnings[0].getMessage()
        last_swap = agent._last_swap
        assert last_swap is not None
        poll(agent, clock, POLL_SECONDS)  # nothing foreign is loaded: keep, no retry
        assert server.keep_alives() == [0, 0]


def test_job_assigned_during_owner_use_gets_worker_busy_and_nothing_is_unloaded():
    clock = Clock()
    with FakeOllama(loaded=["chat"]) as server:
        agent = make_agent(server, clock)
        poll(agent, clock)
        server.load("embed")
        poll(agent, clock, POLL_SECONDS)
        ws = FakeWs()
        asyncio.run(agent._assign(ws, {"job_id": "j1", "model": "chat", "messages": USER}))
        assert [(m["code"], m["retryable"]) for m in ws.sent] == [("worker_busy", True)]
        assert set(server.loaded) == {"embed"} and server.unloads() == []
        assert "j1" not in agent._jobs


def test_a_job_that_needs_the_room_of_a_foreign_model_waits_and_never_unloads_it():
    clock = Clock()
    with FakeOllama(loaded=["embed"]) as server:
        agent = make_agent(server, clock)
        agent._model_fit = {"type": "model_fit", "usable_gb": 8.5, "models": [{"model": "chat", "required_gb": 8}]}
        refusal, _ = asyncio.run(agent._prepare_load(agent._ollama_adapter(), "j1", "chat", 0.05))
        assert refusal["code"] == "worker_busy"
        assert server.unloads() == [] and set(server.loaded) == {"embed"}


def test_unreadable_ps_counts_as_activity_and_unloads_nothing(monkeypatch):
    clock = Clock()
    with FakeOllama(loaded=["chat"]) as server:
        agent = make_agent(server, clock)
        poll(agent, clock)
        server.load("embed")
        poll(agent, clock, POLL_SECONDS)
        real = OllamaRuntime.ps

        def broken(self):
            raise OSError("down")

        monkeypatch.setattr(OllamaRuntime, "ps", broken)
        poll(agent, clock, OWNER_IDLE_SECONDS)  # unreadable: activity
        monkeypatch.setattr(OllamaRuntime, "ps", real)
        poll(agent, clock, POLL_SECONDS)  # readable again, the idle clock restarted
        assert server.unloads() == [] and set(server.loaded) == {"embed"}


def test_status_json_carries_the_owner_use_field():
    clock = Clock()
    with FakeOllama(loaded=["chat"]) as server:
        agent = make_agent(server, clock)
        poll(agent, clock)
        assert state.read_json(state.STATUS_FILE).get("owner_use") is None
        server.load("embed")
        poll(agent, clock, POLL_SECONDS)
        written = state.read_json(state.STATUS_FILE)["owner_use"]
        assert written["models"] == ["embed"] and 0 < written["idle_remaining_seconds"] <= OWNER_IDLE_SECONDS


def test_the_worker_sends_keep_alive_only_as_zero():
    """A load request and a chat stream carry no ``keep_alive`` that could shorten ``OLLAMA_KEEP_ALIVE``."""
    with FakeOllama() as server:
        adapter = OllamaRuntime(server.url)
        adapter.load("chat")

        async def stream():
            return [e async for e in adapter.astream_chat("chat", USER, {"max_tokens": 1})]

        try:
            asyncio.run(stream())
        except Exception:  # the fake has no /api/chat answer; only the request body matters
            pass
        assert server.keep_alives() == []
