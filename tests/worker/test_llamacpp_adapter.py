import asyncio
import json
import logging

import httpx
import pytest

from worker.runtimes.base import RuntimeAdapter, RuntimeStreamError
from worker.runtimes.llamacpp import LlamaCppAdapter, LlamaLoadPlan


class FakeProc:
    def __init__(self, pid):
        self.pid, self.code, self.terminated = pid, None, False

    def poll(self):
        return self.code

    def terminate(self):
        self.terminated, self.code = True, 0

    def kill(self):
        self.code = -9

    def wait(self, timeout=None):
        return self.code


class Env:
    def __init__(self, tmp_path, handler=None):
        root = tmp_path / "llamacpp"
        (root / "versions" / "b1-windows-cuda12").mkdir(parents=True)
        (root / "versions" / "b1-windows-cuda12" / "llama-server.exe").write_bytes(b"x")
        (root / "current").write_text("b1-windows-cuda12", encoding="utf-8")
        self.model = tmp_path / "m.gguf"
        self.model.write_bytes(b"0" * 1000)
        self.commands, self.procs, self.apps = [], [], {}
        self.handler = handler or self.default_handler
        self.keys = iter(f"secret-key-{i}" for i in range(10))
        self.ports = iter(range(41000, 41010))
        self.sleeps = []

        async def sleep(s):
            self.sleeps.append(s)

        self.adapter = LlamaCppAdapter(
            root, spawn=self.spawn, http=lambda: httpx.AsyncClient(transport=httpx.MockTransport(self.handler)),
            gpu_apps=lambda: self.apps, pick_port=lambda: next(self.ports), make_key=lambda: next(self.keys), sleep=sleep,
        )

    def spawn(self, command):
        self.commands.append(command)
        proc = FakeProc(100 + len(self.procs))
        self.procs.append(proc)
        return proc

    def default_handler(self, request):
        if request.url.path in ("/health", "/props"):
            return httpx.Response(200, json={})
        sse = (
            'data: {"choices":[{"delta":{"reasoning_content":"think"}}]}\n\n'
            'data: {"choices":[{"delta":{"content":"hi"}}]}\n\n'
            'data: {"choices":[{"delta":{},"finish_reason":"stop"}],"usage":{"prompt_tokens":3,"completion_tokens":2}}\n\n'
            "data: [DONE]\n\n"
        )
        return httpx.Response(200, content=sse.encode())

    def plan(self, context=4096):
        return LlamaLoadPlan(str(self.model), context, 2)


def run(coro):
    return asyncio.run(coro)


def test_contract_and_discover(tmp_path):
    env = Env(tmp_path)
    assert isinstance(env.adapter, RuntimeAdapter) and env.adapter.managed
    info = run(env.adapter.discover())
    assert info.name == "llamacpp" and info.kind == "managed" and info.version == "b1-windows-cuda12"
    assert run(LlamaCppAdapter(tmp_path / "none", spawn=env.spawn).discover()) is None


def test_load_uses_loopback_random_port_and_never_logs_key(tmp_path, caplog):
    env = Env(tmp_path)
    caplog.set_level(logging.DEBUG)
    result = run(env.adapter.load("m", env.plan()))
    cmd = env.commands[0]
    assert result.context == 4096
    assert cmd[cmd.index("--host") + 1] == "127.0.0.1" and cmd[cmd.index("--port") + 1] == "41000"
    assert cmd[cmd.index("--api-key") + 1] == "secret-key-0" and cmd[cmd.index("--ctx-size") + 1] == "4096"
    assert "secret-key-0" not in caplog.text and "--cpu-moe" not in cmd


def test_same_context_reuses_and_new_context_restarts(tmp_path):
    env = Env(tmp_path)
    run(env.adapter.load("m", env.plan(4096)))
    run(env.adapter.load("m", env.plan(4096)))
    assert len(env.commands) == 1
    run(env.adapter.load("m", env.plan(8192)))
    assert len(env.commands) == 2 and env.procs[0].terminated
    assert [e.context for e in run(env.adapter.catalog())] == [8192]


def test_stop_and_unload_terminate_processes(tmp_path):
    env = Env(tmp_path)
    run(env.adapter.load("a", env.plan()))
    run(env.adapter.load("b", env.plan()))
    run(env.adapter.unload("a"))
    assert env.procs[0].terminated and not env.procs[1].terminated
    run(env.adapter.stop())
    assert env.procs[1].terminated and run(env.adapter.catalog()) == []


def test_memory_reads_server_and_nvidia_smi(tmp_path):
    env = Env(tmp_path)
    run(env.adapter.load("m", env.plan()))
    env.apps[100] = 5000
    mem = run(env.adapter.memory())["m"]
    assert (mem.vram_bytes, mem.offloaded_bytes) == (5000, 0)
    env.apps[100] = 400  # less than the 1000 weight bytes: part is elsewhere
    assert run(env.adapter.memory())["m"].offloaded_bytes == 600


def test_stream_chat_separates_reasoning(tmp_path):
    env = Env(tmp_path)
    run(env.adapter.load("m", env.plan()))

    async def collect():
        return [c async for c in env.adapter.stream_chat({"model": "m", "messages": [{"role": "user", "content": "x"}], "params": {"temperature": 0}})]

    chunks = run(collect())
    assert "".join(c.reasoning for c in chunks) == "think" and "".join(c.content for c in chunks) == "hi"
    assert chunks[-1].finish_reason == "stop" and chunks[-1].usage == {"prompt_tokens": 3, "completion_tokens": 2}


def test_stream_chat_oom_and_not_loaded(tmp_path):
    def handler(request):
        if request.url.path == "/v1/chat/completions":
            return httpx.Response(500, content=b"cudaMalloc failed: out of memory")
        return httpx.Response(200, json={})

    env = Env(tmp_path, handler)
    run(env.adapter.load("m", env.plan()))

    async def go(model):
        return [c async for c in env.adapter.stream_chat({"model": model, "messages": []})]

    with pytest.raises(RuntimeStreamError) as err:
        run(go("m"))
    assert err.value.code == "runtime_out_of_memory"
    with pytest.raises(RuntimeStreamError) as err:
        run(go("other"))
    assert err.value.code == "runtime_model_not_loaded"


def test_supervise_restarts_with_backoff_then_marks_failed(tmp_path):
    reports = []
    env = Env(tmp_path)
    env.adapter._on_failure = lambda m, r: reports.append((m, r))
    env.adapter._max_restarts = 1
    run(env.adapter.load("m", env.plan()))
    env.procs[0].code = 1
    assert run(env.adapter.supervise()) == ["m"] and len(env.commands) == 2
    assert env.sleeps and env.sleeps[0] == 1.0
    env.procs[1].code = 1
    assert run(env.adapter.supervise()) == []
    assert env.adapter.failed_models() == ["m"] and ("m", "runtime_failed") in reports
    assert run(env.adapter.catalog()) == []


def test_start_failure_stops_process(tmp_path):
    env = Env(tmp_path, lambda r: httpx.Response(503, json={}))
    env.adapter._start_timeout = 0
    with pytest.raises(RuntimeStreamError) as err:
        run(env.adapter.load("m", env.plan()))
    assert err.value.code == "runtime_start_timeout" and env.procs[0].terminated
    assert json.dumps(run(env.adapter.catalog())) == "[]"
