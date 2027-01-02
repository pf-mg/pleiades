"""GPU-only execution against a fake Ollama HTTP server.

The fake keeps a memory table behind ``/api/ps``: ``/api/chat`` loads a model that is not resident, and
``/api/generate`` with ``keep_alive`` 0 unloads it.
"""

import asyncio
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from cli import agent as agent_module
from cli.agent import Agent, RuntimeSettings, announce
from runtimes.base import GenParams
from runtimes.ollama import GPU_LAYERS, OllamaRuntime
from runtimes.registry import RuntimeRegistry

GIB = 1024**3
TOKEN = "pld_wk_" + "x" * 20
USER = [{"role": "user", "content": "x"}]
SECURITY = {"runtimes": {"ollama": {"ok": True, "issues": []}}}


class FakeOllama:
    """Loopback Ollama stub with ``/api/tags``, ``/api/ps``, ``/api/chat`` and ``/api/generate``."""

    def __init__(self, tags=None, loaded=None, vram_fraction=1.0):
        self.tags = dict(tags or {})  # name -> size on disk
        self.loaded = [dict(m) for m in (loaded or [])]  # /api/ps entries
        self.vram_fraction = vram_fraction  # share of a new load that fits in VRAM
        self.ps_status = 200
        self.requests: list[dict] = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):
                pass

            def _reply(self, status, payload):
                data = json.dumps(payload).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                outer.requests.append({"method": "GET", "path": self.path, "body": None})
                if self.path == "/api/tags":
                    self._reply(200, {"models": [{"name": n, "size": s} for n, s in outer.tags.items()]})
                elif self.path == "/api/ps":
                    if outer.ps_status != 200:
                        self._reply(outer.ps_status, {"error": "down"})
                    else:
                        self._reply(200, {"models": outer.loaded})
                else:
                    self._reply(404, {})

            def do_POST(self):
                length = int(self.headers.get("Content-Length") or 0)
                body = json.loads(self.rfile.read(length) or b"{}")
                outer.requests.append({"method": "POST", "path": self.path, "body": body})
                model = body.get("model")
                if self.path == "/api/generate":
                    if body.get("keep_alive") == 0:
                        outer.loaded = [m for m in outer.loaded if m["name"] != model]
                    elif not any(m["name"] == model for m in outer.loaded):  # a request with no prompt loads the model
                        size = outer.tags.get(model, GIB)
                        outer.loaded.append({"name": model, "size": size, "size_vram": int(size * outer.vram_fraction)})
                    self._reply(200, {"model": model, "done": True})
                elif self.path == "/api/chat":
                    if not any(m["name"] == model for m in outer.loaded):
                        size = outer.tags.get(model, GIB)
                        outer.loaded.append({"name": model, "size": size, "size_vram": int(size * outer.vram_fraction)})
                    lines = [
                        {"message": {"content": "he"}, "done": False},
                        {"message": {"content": "llo"}, "done": True, "done_reason": "stop"},
                    ]
                    if not body.get("stream"):
                        self._reply(200, {"message": {"content": "hello"}, "done": True})
                        return
                    data = ("\n".join(json.dumps(line) for line in lines) + "\n").encode()
                    self.send_response(200)
                    self.send_header("Content-Type", "application/x-ndjson")
                    self.send_header("Content-Length", str(len(data)))
                    self.end_headers()
                    self.wfile.write(data)
                else:
                    self._reply(404, {})

        self._httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self._httpd.server_address[1]}"

    def __enter__(self):
        self._thread.start()
        return self

    def __exit__(self, *exc):
        self._httpd.shutdown()
        self._httpd.server_close()
        self._thread.join(timeout=5)

    def paths(self, method="POST") -> list[str]:
        return [r["path"] for r in self.requests if r["method"] == method]

    def unloads(self) -> list[str]:
        return [r["body"]["model"] for r in self.requests if r["path"] == "/api/generate" and r["body"].get("keep_alive") == 0]


class FakeWs:
    def __init__(self):
        self.sent: list[dict] = []

    async def send(self, raw):
        self.sent.append(json.loads(raw))

    def types(self) -> list[str]:
        return [m["type"] for m in self.sent]


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("PLEIADES_WORKER_HOME", str(tmp_path / "state"))
    monkeypatch.setattr(agent_module, "security_reports", lambda settings, registry: SECURITY)
    monkeypatch.setattr(agent_module, "CONTROL_POLL_SECONDS", 0.01)


def make_agent(server: FakeOllama, model="m", required=None, usable=None):
    adapter = OllamaRuntime(server.url)
    registry = RuntimeRegistry({"ollama": adapter}, mode="ollama")
    agent = Agent("https://s:4001", TOKEN, "box", RuntimeSettings(ollama_url=server.url, runtime="ollama"))
    agent._registry = registry
    agent._announced = {model: "ollama"}
    agent.policy = {model: {"model": model, "state": "available"}}
    if required is not None:
        agent._model_fit = {"type": "model_fit", "usable_gb": usable, "models": [{"model": model, "required_gb": required}]}
    return agent, adapter


def run_job(agent, adapter, ws, model="m", job_id="j1"):
    async def scenario():
        agent._job_model[job_id] = model
        await agent._generate(ws, adapter, job_id, model, USER, {}, 30)

    asyncio.run(scenario())


# ---------------------------------------------------------------- adapter
def test_generation_requests_ask_for_every_layer_on_the_gpu():
    with FakeOllama(tags={"m": GIB}) as server:
        adapter = OllamaRuntime(server.url)
        adapter.generate("m", USER, GenParams())

        async def stream():
            return [e async for e in adapter.astream_chat("m", USER, {"temperature": 0.2, "max_tokens": 5})]

        events = asyncio.run(stream())
    chats = [r["body"] for r in server.requests if r["path"] == "/api/chat"]
    assert len(chats) == 2
    assert all(body["options"]["num_gpu"] == GPU_LAYERS == 999 for body in chats)
    assert chats[1]["options"]["temperature"] == 0.2 and chats[1]["options"]["num_predict"] == 5
    assert "".join(e.delta for e in events) == "hello"


def test_loaded_reads_api_ps_and_raises_when_ollama_fails():
    ps = [{"name": "a", "size": 100, "size_vram": 60}]
    with FakeOllama(loaded=ps) as server:
        adapter = OllamaRuntime(server.url)
        assert adapter.loaded() == [{"name": "a", "size": 100, "size_vram": 60}]
        server.ps_status = 500
        with pytest.raises(Exception):
            adapter.loaded()


def test_unload_posts_keep_alive_zero_and_frees_the_model():
    with FakeOllama(loaded=[{"name": "a", "size": 100, "size_vram": 100}]) as server:
        adapter = OllamaRuntime(server.url)
        adapter.unload("a")
        assert adapter.loaded() == []
    request = next(r for r in server.requests if r["path"] == "/api/generate")
    assert request["body"] == {"model": "a", "keep_alive": 0}


def test_hello_models_carry_size_bytes_from_the_model_list():
    with FakeOllama(tags={"a": 5 * GIB, "b": 2 * GIB}) as server:
        _, adapter = make_agent(server, model="a")
        registry = RuntimeRegistry({"ollama": adapter}, mode="ollama")
        models = announce(RuntimeSettings(ollama_url=server.url, runtime="ollama"), registry, SECURITY)
    assert {m["name"]: m["size_bytes"] for m in models} == {"a": 5 * GIB, "b": 2 * GIB}


# ---------------------------------------------------------------- residency
def test_new_load_fully_in_vram_streams_the_answer():
    with FakeOllama(tags={"m": 4 * GIB}, vram_fraction=1.0) as server:
        agent, adapter = make_agent(server)
        ws = FakeWs()
        run_job(agent, adapter, ws)
    assert ws.types() == ["chunk", "chunk", "done"]
    assert server.unloads() == []


def test_offloaded_new_load_is_unloaded_and_fails_with_a_retryable_error_before_any_chunk():
    with FakeOllama(tags={"m": 4 * GIB}, vram_fraction=0.5) as server:
        agent, adapter = make_agent(server)
        ws = FakeWs()
        run_job(agent, adapter, ws)
        assert server.loaded == []
    assert ws.types() == ["error"]
    assert ws.sent[0]["code"] == "model_offloaded" and ws.sent[0]["retryable"] is True
    assert server.unloads() == ["m"]


def test_already_loaded_model_skips_the_residency_check():
    with FakeOllama(tags={"m": 4 * GIB}, loaded=[{"name": "m", "size": 4 * GIB, "size_vram": 4 * GIB}]) as server:
        agent, adapter = make_agent(server)
        ws = FakeWs()
        run_job(agent, adapter, ws)
    assert ws.types() == ["chunk", "chunk", "done"]
    assert server.paths("GET").count("/api/ps") == 1  # only the load plan, no check after the first event


def test_api_ps_failure_fails_closed_and_the_job_never_runs():
    with FakeOllama(tags={"m": GIB}) as server:
        server.ps_status = 500
        agent, adapter = make_agent(server)
        ws = FakeWs()
        run_job(agent, adapter, ws)
    assert ws.types() == ["error"]
    assert ws.sent[0]["code"] == "runtime_unavailable" and ws.sent[0]["retryable"] is True
    assert "/api/chat" not in server.paths()


# ---------------------------------------------------------------- load plan
def test_plan_load_unloads_idle_models_before_the_job_runs():
    loaded = [{"name": "idle", "size": 8 * GIB, "size_vram": 8 * GIB}]
    with FakeOllama(tags={"m": 4 * GIB, "idle": 8 * GIB}, loaded=loaded) as server:
        agent, adapter = make_agent(server, required=4, usable=10)
        adapter.own_loaded.add("idle")  # the Worker loaded it: the adapter may unload it
        ws = FakeWs()
        run_job(agent, adapter, ws)
    assert server.unloads() == ["idle"]
    posts = server.paths()
    assert posts.index("/api/generate") < posts.index("/api/chat")
    assert ws.types()[-1] == "done"


def test_plan_load_waits_while_a_busy_model_holds_the_gpu():
    loaded = [{"name": "busy", "size": 8 * GIB, "size_vram": 8 * GIB}]
    with FakeOllama(tags={"m": 4 * GIB, "busy": 8 * GIB}, loaded=loaded) as server:
        agent, adapter = make_agent(server, required=4, usable=10)
        adapter.own_loaded.add("busy")
        ws = FakeWs()
        agent._job_model["other"] = "busy"

        async def scenario():
            agent._job_model["j1"] = "m"
            task = asyncio.create_task(agent._generate(ws, adapter, "j1", "m", USER, {}, 30))
            await asyncio.sleep(0.2)
            waiting = (list(ws.sent), "/api/chat" in server.paths(), server.unloads())
            agent._job_model.pop("other")  # the busy model ends
            await task
            return waiting

        sent, chatted, unloaded = asyncio.run(scenario())
    assert sent == [] and chatted is False and unloaded == []  # nothing ran while the model was busy
    assert server.unloads() == ["busy"]
    assert ws.types()[-1] == "done"


# ---------------------------------------------------------------- heartbeats
def _first_heartbeat(agent, ws):
    async def scenario():
        task = asyncio.create_task(agent._heartbeats(ws))
        for _ in range(200):
            if "heartbeat" in ws.types():
                break
            await asyncio.sleep(0.01)
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)

    asyncio.run(scenario())
    return next(m for m in ws.sent if m["type"] == "heartbeat")


def test_heartbeat_reports_the_loaded_models(monkeypatch):
    monkeypatch.setattr(agent_module, "HEARTBEAT_SECONDS", 0.01)
    loaded = [{"name": "m", "size": 100, "size_vram": 60}]
    with FakeOllama(tags={"m": 100}, loaded=loaded) as server:
        agent, _ = make_agent(server)
        beat = _first_heartbeat(agent, FakeWs())
    assert beat["loaded"] == [{"name": "m", "size": 100, "size_vram": 60}]


def test_heartbeat_omits_loaded_when_api_ps_fails(monkeypatch):
    monkeypatch.setattr(agent_module, "HEARTBEAT_SECONDS", 0.01)
    with FakeOllama(tags={"m": 100}) as server:
        server.ps_status = 500
        agent, _ = make_agent(server)
        beat = _first_heartbeat(agent, FakeWs())
    assert "loaded" not in beat


def test_heartbeat_keeps_the_managed_runtime_reported_safe_by_the_hello(monkeypatch):
    """A beat replaced the security of the hello and dropped llama.cpp, so the Gateway refused pushes with
    runtime_not_safe and the Worker stopped announcing the managed models in strict mode."""
    from types import SimpleNamespace

    monkeypatch.setattr(agent_module, "HEARTBEAT_SECONDS", 0.01)
    with FakeOllama(tags={"m": 100}) as server:
        agent, _ = make_agent(server)
        managed = SimpleNamespace(name="llamacpp", managed=True)
        monkeypatch.setattr(agent._manager, "active", lambda: [managed])
        beat = _first_heartbeat(agent, FakeWs())
    assert beat["security"]["runtimes"]["llamacpp"] == {"ok": True, "issues": []}
    assert agent._security["runtimes"]["llamacpp"]["ok"] is True