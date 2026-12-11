"""Model allocation in the worker: allowed sources, vLLM arguments, Ollama pull and vLLM processes (Requirement 25)."""
import asyncio
import json
import sys
import textwrap
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from cli.agent import Agent, RuntimeSettings, announce, build_registry
from cli.allocation import (
    AllocationRefusedError,
    VllmProcesses,
    check_source,
    model_source,
    parse_sources,
    pull_ollama_model,
    vllm_flags,
)
from runtimes.vllm import VllmRuntime

OK = {"runtimes": {"ollama": {"ok": True, "issues": []}, "vllm": {"ok": True, "issues": []}}}


# --- sources -----------------------------------------------------------------------------


def test_default_sources_are_the_two_public_registries():
    assert parse_sources(None) == ("ollama.com", "huggingface.co")
    assert parse_sources("") == ()
    assert parse_sources("registry.ollama.ai, hf.co ,local") == ("ollama.com", "huggingface.co", "local")


@pytest.mark.parametrize(
    "model, runtime, source",
    [
        ("llama3:8b", "ollama", "ollama.com"),
        ("library/llama3", "ollama", "ollama.com"),
        ("hf.co/org/repo:Q4_K_M", "ollama", "huggingface.co"),
        ("models.example.org/team/m", "ollama", "models.example.org"),
        ("org/model", "vllm", "huggingface.co"),
        ("/srv/models/m", "vllm", "local"),
        ("C:\\models\\m", "vllm", "local"),
    ],
)
def test_model_source(model, runtime, source):
    assert model_source(model, runtime) == source


def test_a_source_that_is_not_allowed_is_refused():
    check_source("llama3:8b", "ollama", ("ollama.com",))
    for model, runtime, sources in [
        ("hf.co/org/repo", "ollama", ("ollama.com",)),
        ("org/model", "vllm", ("ollama.com",)),
        ("/srv/m", "vllm", ("huggingface.co",)),
        ("/srv/m", "ollama", ("local",)),
        ("llama3", "ollama", ()),
        ("bad name; rm -rf", "ollama", ("ollama.com",)),
    ]:
        with pytest.raises(AllocationRefusedError):
            check_source(model, runtime, sources)
    check_source("/srv/m", "vllm", ("local",))


# --- vLLM arguments ----------------------------------------------------------------------


def test_vllm_flags_for_the_profile_arguments():
    flags = vllm_flags({"tensor_parallel_size": 4, "gpu_memory_utilization": 0.9, "enforce_eager": True, "dtype": "bfloat16"})
    assert flags == ["--dtype", "bfloat16", "--enforce-eager", "--gpu-memory-utilization", "0.9", "--tensor-parallel-size", "4"]


@pytest.mark.parametrize(
    "arguments",
    [
        {"host": "0.0.0.0"},
        {"api_key": "x"},
        {"trust_remote_code": True},
        {"tensor_parallel_size": 0},
        {"tensor_parallel_size": 1.5},
        {"tensor_parallel_size": True},
        {"dtype": "auto; rm"},
        {"enforce_eager": "yes"},
    ],
)
def test_vllm_flags_refuse_unknown_or_malformed_arguments(arguments):
    with pytest.raises(AllocationRefusedError):
        vllm_flags(arguments)


# --- fake runtimes -----------------------------------------------------------------------


class FakeOllama(ThreadingHTTPServer):
    def __init__(self):
        super().__init__(("127.0.0.1", 0), self.Handler)
        self.installed = ["present:latest"]
        self.pulled = []
        self.fail_pull = False
        threading.Thread(target=self.serve_forever, daemon=True).start()

    @property
    def url(self):
        return f"http://127.0.0.1:{self.server_port}"

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def do_GET(self):
            body = json.dumps({"models": [{"name": n} for n in self.server.installed]}).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self):
            payload = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            self.send_response(200)
            self.end_headers()
            if self.server.fail_pull:
                self.wfile.write(b'{"error":"pull model manifest: file does not exist"}\n')
                return
            self.wfile.write(b'{"status":"pulling manifest"}\n{"status":"success"}\n')
            self.server.pulled.append(payload["model"])
            self.server.installed.append(payload["model"] + ("" if ":" in payload["model"] else ":latest"))


FAKE_VLLM = textwrap.dedent(
    """
    import sys, json
    from http.server import BaseHTTPRequestHandler, HTTPServer
    args = sys.argv[1:]
    assert args[0] == "serve"
    model = args[1]
    opt = {args[i]: args[i + 1] for i in range(2, len(args) - 1) if args[i].startswith("--")}
    class H(BaseHTTPRequestHandler):
        def log_message(self, *a): pass
        def do_GET(self):
            if self.headers.get("Authorization") != "Bearer " + opt["--api-key"]:
                self.send_response(401); self.end_headers(); return
            body = json.dumps({"data": [{"id": model}], "args": opt}).encode()
            self.send_response(200); self.send_header("Content-Length", str(len(body))); self.end_headers()
            self.wfile.write(body)
    HTTPServer((opt["--host"], int(opt["--port"])), H).serve_forever()
    """
)


@pytest.fixture()
def ollama():
    server = FakeOllama()
    yield server
    server.shutdown()


@pytest.fixture()
def vllm_command(tmp_path):
    script = tmp_path / "fake_vllm.py"
    script.write_text(FAKE_VLLM, encoding="utf-8")
    return [sys.executable, str(script)]


def test_pull_skips_an_installed_model_and_reports_a_failure(ollama):
    asyncio.run(pull_ollama_model(ollama.url, "present"))
    assert ollama.pulled == []
    asyncio.run(pull_ollama_model(ollama.url, "new-model:1b"))
    assert ollama.pulled == ["new-model:1b"]
    ollama.fail_pull = True
    with pytest.raises(RuntimeError, match="pull_failed"):
        asyncio.run(pull_ollama_model(ollama.url, "other"))


def test_vllm_process_serves_on_loopback_with_a_key_and_stops(vllm_command):
    async def go():
        adapter = VllmRuntime("http://127.0.0.1:9", None)
        processes = VllmProcesses(adapter, vllm_command, start_timeout=30)
        await processes.start("org/model", {"tensor_parallel_size": 2})
        try:
            assert processes.running() == ["org/model"]
            assert adapter.list_models() == ["org/model"]
            url, key = adapter._managed["org/model"]
            assert url.startswith("http://127.0.0.1:") and len(key) >= 32
            import httpx

            assert httpx.get(f"{url}/v1/models", trust_env=False).status_code == 401
            args = httpx.get(f"{url}/v1/models", headers={"Authorization": f"Bearer {key}"}, trust_env=False).json()["args"]
            assert args["--host"] == "127.0.0.1" and args["--tensor-parallel-size"] == "2"
        finally:
            await processes.stop_all()
        assert processes.running() == [] and adapter.managed_models == []

    asyncio.run(go())


def test_vllm_process_that_exits_is_reported(tmp_path):
    script = tmp_path / "exit.py"
    script.write_text("raise SystemExit(3)", encoding="utf-8")

    async def go():
        processes = VllmProcesses(VllmRuntime("http://127.0.0.1:9", None), [sys.executable, str(script)], start_timeout=30)
        with pytest.raises(RuntimeError, match="vllm_exited"):
            await processes.start("org/model", {})

    asyncio.run(go())


# --- the agent ---------------------------------------------------------------------------


class FakeSocket:
    def __init__(self):
        self.sent = []

    async def send(self, text):
        self.sent.append(json.loads(text))

    def of(self, kind):
        return [m for m in self.sent if m["type"] == kind]


def make_agent(ollama_url, vllm_command=None, **settings):
    values = {"ollama_url": ollama_url, "vllm_url": "http://127.0.0.1:9", "runtime": "auto", "vllm_start_timeout": 30.0, **settings}
    if vllm_command:
        values["vllm_command"] = vllm_command
    agent = Agent("http://127.0.0.1:1", "token", "w", RuntimeSettings(**values))
    agent._registry = build_registry(agent.settings, agent._vllm_adapter)
    agent._security = OK
    agent._status = lambda connected: None
    return agent


def test_announce_only_lists_the_allocated_models():
    class Registry:
        def active_runtimes(self):
            return [type("A", (), {"name": "ollama"})()]

        def models_for(self, name):
            return ["a:latest", "b:latest", "c"]

    settings = RuntimeSettings()
    names = lambda allocation: [m["name"] for m in announce(settings, Registry(), OK, allocation)]
    assert names(None) == ["a:latest", "b:latest", "c"]
    assert names({"a", "c"}) == ["a:latest", "c"]
    assert names(set()) == []


def test_ollama_allocation_pulls_what_entered_and_stops_announcing_what_left(ollama):
    ollama.installed = ["present:latest", "left:latest"]

    async def go():
        agent, ws = make_agent(ollama.url, runtime="ollama"), FakeSocket()
        await agent._apply_allocation(ws, {"managed": True, "models": [{"model": "present"}, {"model": "new-model:1b"}]})
        assert ollama.pulled == ["new-model:1b"]
        assert sorted(agent._announced) == ["new-model:1b", "present:latest"]
        last = ws.of("models")[-1]["models"]
        assert sorted(m["name"] for m in last) == ["new-model:1b", "present:latest"]
        assert ws.of("allocation_result")[0]["models"] == [
            {"model": "present", "status": "ready"},
            {"model": "new-model:1b", "status": "ready"},
        ]
        assert "left:latest" in ollama.installed  # nothing is deleted from the disk
        await agent._apply_allocation(ws, {"managed": False})  # unmanaged again: everything is announced
        assert "left:latest" in agent._announced

    asyncio.run(go())


def test_a_model_from_a_source_that_is_not_allowed_is_not_pulled(ollama):
    async def go():
        agent, ws = make_agent(ollama.url, runtime="ollama", model_sources=("ollama.com",)), FakeSocket()
        await agent._apply_allocation(ws, {"managed": True, "models": [{"model": "hf.co/org/repo:Q4"}, {"model": "bad;name"}]})
        assert ollama.pulled == []
        assert [(o["status"], o["code"]) for o in ws.of("allocation_result")[0]["models"]] == [
            ("refused", "model_source_not_allowed"),
            ("refused", "model_name_invalid"),
        ]
        assert agent._announced == {}

    asyncio.run(go())


def test_a_failed_pull_is_reported_without_stopping_the_agent(ollama):
    ollama.fail_pull = True

    async def go():
        agent, ws = make_agent(ollama.url, runtime="ollama"), FakeSocket()
        await agent._apply_allocation(ws, {"managed": True, "models": [{"model": "missing"}]})
        assert ws.of("allocation_result")[0]["models"] == [{"model": "missing", "status": "failed", "code": "pull_failed"}]

    asyncio.run(go())


def test_vllm_allocation_starts_and_stops_processes_with_the_profile_arguments(ollama, vllm_command):
    async def go():
        agent, ws = make_agent(ollama.url, vllm_command, runtime="vllm"), FakeSocket()
        try:
            await agent._apply_allocation(ws, {"managed": True, "models": [{"model": "org/big", "vllm_args": {"tensor_parallel_size": 4}}]})
            assert agent._announced == {"org/big": "vllm"}
            assert agent._vllm.running() == ["org/big"]
            assert ws.of("allocation_result")[0]["models"] == [{"model": "org/big", "status": "ready"}]
            await agent._apply_allocation(ws, {"managed": True, "models": []})
            assert agent._vllm.running() == [] and agent._announced == {}
        finally:
            await agent._vllm.stop_all()

    asyncio.run(go())


def test_vllm_arguments_that_are_not_allowed_are_refused_before_a_process_starts(ollama, vllm_command):
    async def go():
        agent, ws = make_agent(ollama.url, vllm_command, runtime="vllm"), FakeSocket()
        await agent._apply_allocation(ws, {"managed": True, "models": [{"model": "org/m", "vllm_args": {"host": "0.0.0.0"}}]})
        assert agent._vllm.running() == []
        assert ws.of("allocation_result")[0]["models"][0]["code"] == "vllm_argument_not_allowed"

    asyncio.run(go())
