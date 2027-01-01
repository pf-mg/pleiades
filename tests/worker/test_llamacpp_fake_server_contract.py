"""LlamaCppAdapter against a fake llama-server over real loopback HTTP."""
import asyncio
import socket
import sys
from pathlib import Path

import httpx
import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent))
from fake_llama_server import FakeLlamaSpawner  # noqa: E402
from worker.runtimes.base import RuntimeAdapter, RuntimeStreamError  # noqa: E402
from worker.runtimes.llamacpp import LlamaCppAdapter, LlamaLoadPlan  # noqa: E402


def run(coro):
    return asyncio.run(coro)


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
def env(tmp_path):
    root = tmp_path / "llamacpp"
    version = root / "versions" / "b1-windows-cuda12"
    version.mkdir(parents=True)
    (version / "llama-server.exe").write_bytes(b"x")
    (root / "current").write_text("b1-windows-cuda12", encoding="utf-8")
    model = tmp_path / "m.gguf"
    model.write_bytes(b"0" * 1000)
    spawner = FakeLlamaSpawner()
    sleeps: list[float] = []

    async def sleep(s):
        sleeps.append(s)

    keys = iter(f"fake-key-{i}" for i in range(10))
    adapter = LlamaCppAdapter(
        root, spawn=spawner.spawn, gpu_apps=lambda: {1000: 400},
        http=lambda: httpx.AsyncClient(trust_env=False), pick_port=_free_port,
        make_key=lambda: next(keys), sleep=sleep,
    )
    adapter.model, adapter.spawner, adapter.sleeps = model, spawner, sleeps
    yield adapter
    spawner.close()


def plan(env, context=4096):
    return LlamaLoadPlan(str(env.model), context, 1)


def test_load_catalog_memory_and_stream_against_fake_server(env):
    assert isinstance(env, RuntimeAdapter)
    assert run(env.load("m", plan(env))).context == 4096
    assert [(e.name, e.loaded, e.context) for e in run(env.catalog())] == [("m", True, 4096)]
    mem = run(env.memory())["m"]
    assert (mem.vram_bytes, mem.offloaded_bytes) == (400, 600)

    async def collect():
        req = {"model": "m", "messages": [{"role": "user", "content": "x"}]}
        return [c async for c in env.stream_chat(req)]

    chunks = run(collect())
    assert "".join(c.reasoning for c in chunks) == "think"
    assert "".join(c.content for c in chunks) == "hi"
    assert chunks[-1].usage == {"prompt_tokens": 3, "completion_tokens": 2}
    proc = env.spawner.procs[0]
    assert ("POST", "/v1/chat/completions") in proc.requests and ("GET", "/props") in proc.requests
    assert proc.bodies[0]["stream"] is True


def test_fake_server_requires_the_generated_key(env):
    run(env.load("m", plan(env)))
    port = int(env.spawner.commands[0][env.spawner.commands[0].index("--port") + 1])
    url = f"http://127.0.0.1:{port}/props"
    assert httpx.get(url, trust_env=False).status_code == 401
    assert httpx.get(url, headers={"Authorization": "Bearer fake-key-0"}, trust_env=False).status_code == 200


def test_restart_on_exit_launches_new_process_and_serves(env):
    run(env.load("m", plan(env)))
    env.spawner.procs[0].crash(1)
    assert run(env.catalog()) == []
    assert run(env.supervise()) == ["m"]
    assert len(env.spawner.procs) == 2 and env.sleeps[0] == 1.0
    assert [e.name for e in run(env.catalog())] == [("m")]

    async def one():
        return [c async for c in env.stream_chat({"model": "m", "messages": []})]

    assert "".join(c.content for c in run(one())) == "hi"


def test_crashed_server_is_not_served_until_restarted(env):
    run(env.load("m", plan(env)))
    env.spawner.procs[0].crash(1)

    async def one():
        return [c async for c in env.stream_chat({"model": "m", "messages": []})]

    with pytest.raises(RuntimeStreamError) as err:
        run(one())
    assert err.value.code == "runtime_model_not_loaded"


def test_stop_on_shutdown_terminates_every_server(env):
    run(env.load("a", plan(env)))
    run(env.load("b", plan(env)))
    procs = list(env.spawner.procs)
    run(env.stop())
    assert all(p.terminated and p.poll() == 0 for p in procs)
    assert run(env.catalog()) == []
    port = int(procs[0].command[procs[0].command.index("--port") + 1])
    with pytest.raises(httpx.HTTPError):
        httpx.get(f"http://127.0.0.1:{port}/health", trust_env=False, timeout=2)
