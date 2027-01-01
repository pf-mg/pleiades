"""The Worker opens no listening TCP port (Requirements 9.1, 9.2): static scan plus a runtime check with the Local_API up."""
import asyncio
import ast
import os
import sys
import uuid
from pathlib import Path

import pytest

from cli import local_api
from cli.local_api import LocalApi

WORKER = Path(__file__).resolve().parents[2] / "worker"
SERVER_NAMES = {"listen", "start_server", "HTTPServer", "ThreadingHTTPServer", "TCPServer", "ThreadingTCPServer", "create_server"}


def _calls(tree: ast.AST):
    for node in ast.walk(tree):
        if isinstance(node, ast.Call):
            func = node.func
            yield node, (func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", ""))


def test_worker_sources_have_no_listening_socket():
    found = []
    for path in sorted(WORKER.rglob("*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node, name in _calls(tree):
            if name in SERVER_NAMES:
                found.append(f"{path.relative_to(WORKER)}:{node.lineno}:{name}")
            if name == "serve" and isinstance(node.func, ast.Attribute) and getattr(node.func.value, "id", "") == "uvicorn":
                found.append(f"{path.relative_to(WORKER)}:{node.lineno}:uvicorn.serve")
    assert not found, found


def test_the_only_tcp_binds_are_ephemeral_loopback_probes():
    """Port probes bind to port 0 on loopback and are closed, never listened on."""
    binds = []
    for path in sorted(WORKER.rglob("*.py")):
        for node, name in _calls(ast.parse(path.read_text(encoding="utf-8"))):
            if name == "bind" and node.args and isinstance(node.args[0], ast.Tuple):
                binds.append((path.name, ast.unparse(node.args[0].elts[1])))
    assert all(port == "0" for _, port in binds), binds


def _listening(proc) -> list:
    try:
        conns = proc.net_connections(kind="inet")
    except AttributeError:  # psutil < 6
        conns = proc.connections(kind="inet")
    return [c for c in conns if c.status == "LISTEN"]


@pytest.fixture
def transport(tmp_path):
    if sys.platform == "win32":
        return local_api.NamedPipeTransport(r"\\.\pipe\pleiades-test-" + uuid.uuid4().hex)
    return local_api.UnixSocketTransport(tmp_path / "w.sock")


class _Backend:
    def status(self):
        return {"connected": True}

    def models(self):
        return []

    async def pause(self, seconds):
        return {"paused": True}

    async def resume(self):
        return {"paused": False}


def test_runtime_local_api_opens_no_listening_tcp_port(transport):
    psutil = pytest.importorskip("psutil")
    me = psutil.Process(os.getpid())

    async def run():
        api = LocalApi(_Backend(), transport)
        await api.start()
        try:
            await asyncio.sleep(0.2)
            return _listening(me) + [c for child in me.children(recursive=True) for c in _listening(child)]
        finally:
            await api.close()

    assert asyncio.run(run()) == []
