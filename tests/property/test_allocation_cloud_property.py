"""Allocations never touch cloud models.

For any Allocation that mixes local and cloud model names, applying it against a recording fake Ollama issues no
pull, delete or unload for a cloud name, reports every cloud name as refused with `cloud_model`, and handles the local
names exactly as it does without the cloud names.

**Validates: Requirements 5.3, 5.4**
"""

from __future__ import annotations

import asyncio
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from hypothesis import given, settings, strategies as st

from cli.agent import Agent, RuntimeSettings, build_registry

_OK = {"runtimes": {"ollama": {"ok": True, "issues": []}}}
_word = st.text(alphabet="abcdefghij", min_size=1, max_size=6)
_local = _word.map(lambda w: f"loc{w}:1b")
_suffix_cloud = st.one_of(_word.map(lambda w: f"c{w}:cloud"), _word.map(lambda w: f"c{w}-cloud"))
_remote_cloud = _word.map(lambda w: f"rem{w}:1b")  # a plain name that Ollama reports with remote_host


class RecordingOllama(ThreadingHTTPServer):
    """Fake Ollama that records every request that is not a tag listing."""

    def __init__(self, installed: list[str], remote: list[str]) -> None:
        super().__init__(("127.0.0.1", 0), self.Handler)
        self.installed = list(installed)
        self.remote = list(remote)
        self.requests: list[tuple[str, str, dict]] = []
        threading.Thread(target=self.serve_forever, kwargs={"poll_interval": 0.01}, daemon=True).start()

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.server_port}"

    def touched(self) -> list[str]:
        """Model names named by any pull, delete, unload (generate/chat) or other change request."""
        names = []
        for _, _, body in self.requests:
            for key in ("model", "name"):
                if isinstance(body.get(key), str):
                    names.append(body[key])
        return names

    def pulled(self) -> list[str]:
        return [b.get("model") for _, p, b in self.requests if p == "/api/pull"]

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args) -> None:
            pass

        def _body(self) -> dict:
            length = int(self.headers.get("Content-Length") or 0)
            try:
                return json.loads(self.rfile.read(length) or b"{}")
            except ValueError:
                return {}

        def do_GET(self) -> None:
            if self.path.split("?")[0] == "/api/tags":
                models = [{"name": n} for n in self.server.installed]
                models += [{"name": n, "remote_host": "https://ollama.com:443", "remote_model": n} for n in self.server.remote]
                payload = {"models": models}
            elif self.path.split("?")[0] == "/api/ps":
                payload = {"models": []}
            else:
                self.server.requests.append(("GET", self.path, {}))
                payload = {}
            body = json.dumps(payload).encode()
            self.send_response(200)
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def _change(self) -> None:
            body = self._body()
            self.server.requests.append((self.command, self.path.split("?")[0], body))
            if self.path == "/api/pull":
                self.send_response(200)
                self.end_headers()
                self.wfile.write(b'{"status":"success"}\n')
                name = body["model"]
                self.server.installed.append(name if ":" in name else name + ":latest")
                return
            data = b"{}"
            self.send_response(200)
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        do_POST = do_DELETE = do_PUT = _change


class _Socket:
    def __init__(self) -> None:
        self.sent: list[dict] = []

    async def send(self, text: str) -> None:
        self.sent.append(json.loads(text))


def _apply(local: list[str], installed: list[str], remote: list[str], models: list[str]):
    server = RecordingOllama(installed, remote)
    try:
        agent = Agent(
            "http://127.0.0.1:1", "token", "w", RuntimeSettings(ollama_url=server.url, vllm_url="http://127.0.0.1:9", runtime="ollama")
        )
        agent._registry = build_registry(agent.settings, agent._vllm_adapter)
        agent._security = _OK
        agent._status = lambda connected: None
        ws = _Socket()
        asyncio.run(agent._apply_allocation(ws, {"managed": True, "models": [{"model": m} for m in models]}))
        results = [m for m in ws.sent if m["type"] == "allocation_result"][0]["models"]
        return server, results, sorted(agent._announced), sorted(server.installed)
    finally:
        server.shutdown()
        server.server_close()


@settings(max_examples=25, deadline=None)
@given(
    local=st.lists(_local, min_size=1, max_size=4, unique=True),
    installed_pick=st.lists(st.booleans(), min_size=4, max_size=4),
    suffix_cloud=st.lists(_suffix_cloud, max_size=3, unique=True),
    remote_cloud=st.lists(_remote_cloud, max_size=3, unique=True),
    cloud_listed=st.booleans(),
    seed=st.randoms(use_true_random=False),
)
def test_allocations_never_touch_cloud_models(local, installed_pick, suffix_cloud, remote_cloud, cloud_listed, seed) -> None:
    installed = [n for n, picked in zip(local, installed_pick) if picked]
    cloud = suffix_cloud + remote_cloud
    # Suffix names may also be installed as remote entries, as `ollama` lists them after `ollama pull x:cloud`.
    remote = remote_cloud + (suffix_cloud if cloud_listed else [])
    mixed = local + cloud
    seed.shuffle(mixed)

    base_server, base_results, base_announced, base_installed = _apply(local, installed, remote, local)
    server, results, announced, installed_after = _apply(local, installed, remote, mixed)

    # No request names a cloud model: no pull, delete, unload or any other change.
    assert not set(server.touched()) & set(cloud)
    # Every cloud name is reported with the code cloud_model, and is never announced.
    by_model = {r["model"]: r for r in results}
    for name in cloud:
        assert by_model[name] == {"model": name, "status": "refused", "code": "cloud_model"}
    assert not set(announced) & set(cloud)
    # The local names behave exactly as without the cloud names.
    assert {r["model"]: r for r in results if r["model"] in local} == {r["model"]: r for r in base_results}
    assert sorted(server.pulled()) == sorted(base_server.pulled())
    assert announced == base_announced
    assert [n for n in installed_after if n not in remote] == [n for n in base_installed if n not in remote]
