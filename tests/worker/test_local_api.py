"""The Local_API of the worker: operations, restricted access, and the pipe or socket transports (Requirement 10)."""
import asyncio
import functools
import inspect
import json
import os
import pathlib
import socket
import stat
import sys
import uuid
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest
from cli import local_api, state
from cli.local_api import AgentBackend, LocalApi


class MemoryTransport:
    """A transport without a pipe: the test calls the handler the server would call."""

    def __init__(self) -> None:
        self.handler = None

    async def start(self, handler) -> None:
        self.handler = handler

    async def close(self) -> None:
        self.handler = None

    async def ask(self, request: dict) -> dict:
        return json.loads(await self.handler(json.dumps(request).encode() + b"\n"))


class FakeBackend:
    def __init__(self) -> None:
        self.calls = []

    def status(self):
        return {"connected": True, "paused": False}

    def models(self):
        return [{"name": "m1", "runtime": "ollama"}]

    async def pause(self, seconds):
        self.calls.append(("pause", seconds))
        return {"paused": True}

    async def resume(self):
        self.calls.append(("resume",))
        return {"paused": False}


def sync(test):
    """Run an async test with ``asyncio.run`` (the suite has no asyncio plugin)."""

    @functools.wraps(test)
    def run(*args, **kwargs):
        return asyncio.run(test(*args, **kwargs))

    run.__signature__ = inspect.signature(test)
    return run


@pytest.fixture
def api():
    transport = MemoryTransport()
    backend = FakeBackend()
    asyncio.run(LocalApi(backend, transport).start())
    return transport, backend


@sync
async def test_four_operations_answer(api):
    transport, backend = api
    assert (await transport.ask({"op": "status"}))["result"]["connected"] is True
    assert (await transport.ask({"op": "models"}))["result"] == [{"name": "m1", "runtime": "ollama"}]
    assert (await transport.ask({"op": "pause", "duration": "1h"}))["ok"] is True
    assert (await transport.ask({"op": "resume"}))["ok"] is True
    assert backend.calls == [("pause", 3600), ("resume",)]


@pytest.mark.parametrize(
    "request_line, code",
    [
        (b"not json\n", "invalid_request"),
        (b"[1]\n", "invalid_request"),
        (b'{"op": "shutdown"}\n', "unknown_operation"),
        (b'{"op": "pause", "duration": "3h"}\n', "invalid_pause_duration"),
        (b'{"op": "pause"}\n', "invalid_pause_duration"),
    ],
)
@sync
async def test_bad_requests_get_an_error_code(api, request_line, code):
    transport, backend = api
    answer = json.loads(await transport.handler(request_line))
    assert answer == {"ok": False, "error": code}
    assert backend.calls == []


# -- the agent as a backend ---------------------------------------------------------------
@pytest.fixture
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("PLEIADES_WORKER_HOME", str(tmp_path / "state"))
    return tmp_path


def fake_agent():
    return SimpleNamespace(
        name="box", worker_id="w1", _connected_since=1.0, _jobs={}, _capacity=lambda: 2, _announced={"b": "ollama", "a": "vllm"},
        _last_error="", _last_capacity=(1, False), _wall_clock=lambda: datetime.now(timezone.utc),
    )  # fmt: skip


@sync
async def test_status_and_models_read_the_agent(home):
    backend = AgentBackend(fake_agent())
    status = backend.status()
    assert status["connected"] is True and status["models"] == ["a", "b"] and status["paused"] is False
    assert [m["name"] for m in backend.models()] == ["a", "b"]


@sync
async def test_pause_and_resume_go_through_the_gateway(home):
    agent = fake_agent()
    sent = []

    def gateway(action, body):
        sent.append((action, body))
        if action == "pause":
            now = datetime.now(timezone.utc)
            return 200, {"paused_until": (now + timedelta(hours=1)).isoformat(), "duration_seconds": 3600, "server_time": now.isoformat()}
        return 200, {"ended": True}

    backend = AgentBackend(agent, gateway)
    paused = await backend.pause(3600)
    assert paused["paused"] is True and 3500 < paused["pause_remaining_seconds"] <= 3600
    assert agent._last_capacity is None  # the next control tick tells the Gateway
    ended = await backend.resume()
    assert ended["paused"] is False and ended["ended"] is True
    assert sent == [("pause", {"duration_seconds": 3600}), ("resume", {})]


@sync
async def test_gateway_refusal_is_passed_on_and_stores_nothing(home):
    backend = AgentBackend(fake_agent(), lambda action, body: (409, {"error": "already_paused"}))
    server = LocalApi(backend, MemoryTransport())
    await server.start()
    answer = json.loads(await server._handle(b'{"op": "pause", "duration": "30m"}\n'))
    assert answer == {"ok": False, "error": "already_paused"}
    assert state.load_pause() is None


# -- transports ---------------------------------------------------------------------------
@pytest.mark.skipif(sys.platform == "win32", reason="Unix sockets")
@sync
async def test_unix_socket_is_private_and_serves(tmp_path):
    path = tmp_path / "run" / "api.sock"
    server = LocalApi(FakeBackend(), local_api.UnixSocketTransport(path))
    await server.start()
    try:
        assert stat.S_IMODE(os.stat(path).st_mode) == 0o600
        reader, writer = await asyncio.open_unix_connection(str(path))
        writer.write(b'{"op": "models"}\n')
        await writer.drain()
        assert json.loads(await reader.readline())["ok"] is True
        writer.close()
    finally:
        await server.close()
    assert not path.exists()


@pytest.mark.skipif(sys.platform != "win32", reason="named pipes")
@sync
async def test_named_pipe_serves_and_has_a_protected_acl():
    name = r"\\.\pipe\pleiades-test-" + uuid.uuid4().hex
    server = LocalApi(FakeBackend(), local_api.NamedPipeTransport(name))
    await server.start()
    try:
        sddl = local_api.pipe_sddl()
        assert sddl.startswith("D:P(A;;GA;;;SY)(A;;GA;;;S-1-")  # protected: SYSTEM and the current user only
        assert "WD" not in sddl and "BU" not in sddl

        def call() -> dict:
            with open(name, "r+b", buffering=0) as pipe:
                pipe.write(b'{"op": "status"}\n')
                return json.loads(pipe.readline())

        assert (await asyncio.to_thread(call))["result"]["connected"] is True
        assert (await asyncio.to_thread(call))["ok"] is True  # a second client gets its own instance
    finally:
        await server.close()


@pytest.mark.skipif(sys.platform != "win32", reason="named pipes")
@sync
async def test_a_second_server_cannot_take_the_same_pipe():
    name = r"\\.\pipe\pleiades-test-" + uuid.uuid4().hex
    first = LocalApi(FakeBackend(), local_api.NamedPipeTransport(name))
    await first.start()
    try:
        with pytest.raises(OSError):
            await LocalApi(FakeBackend(), local_api.NamedPipeTransport(name)).start()
    finally:
        await first.close()


def test_no_tcp_listener_in_the_module():
    source = pathlib.Path(local_api.__file__).read_text(encoding="utf-8")
    assert "AF_INET" not in source and "start_server(" not in source and "socket.socket" not in source
    assert socket  # the module under test never opens a TCP port
