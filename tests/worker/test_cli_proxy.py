"""Corporate proxy: used only for the connection to the Pleiades server, never for the local runtime.

"""
import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from cli import commands, proxy, state
from cli.security import validate_runtime_security

from fakes import FakeOllamaServer

PROXY_NAMES = ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY", "http_proxy", "https_proxy", "all_proxy", "no_proxy")


@pytest.fixture
def env(monkeypatch, tmp_path):
    for name in PROXY_NAMES:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("PLEIADES_WORKER_HOME", str(tmp_path / "state"))
    return monkeypatch


class RecordingProxy:
    """A forward proxy for plain HTTP: records the absolute URL it receives and answers like a server."""

    def __init__(self) -> None:
        self.requests: list[str] = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args) -> None:
                pass

            def do_POST(self) -> None:
                self.rfile.read(int(self.headers.get("Content-Length") or 0))
                outer.requests.append(self.path)
                raw = json.dumps({"worker_id": "w1", "name": "box", "token": "pld_wk_" + "x" * 20}).encode()
                self.send_response(201)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

        self._httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self._httpd.server_address[1]}"

    def __enter__(self):
        self._thread.start()
        return self

    def __exit__(self, *exc) -> None:
        self._httpd.shutdown()
        self._httpd.server_close()
        self._thread.join(timeout=5)


def test_proxy_is_chosen_by_scheme(env):
    env.setenv("HTTPS_PROXY", "http://proxy.invalid:3128")
    assert proxy.server_proxy_url("https://pleiades.invalid:4001") == "http://proxy.invalid:3128"
    assert proxy.server_proxy_url("wss://pleiades.invalid/pleiades/worker/ws") == "http://proxy.invalid:3128"
    assert proxy.server_proxy_url("http://pleiades.invalid:4001") is None
    env.setenv("http_proxy", "http://plain.invalid:3128")
    assert proxy.server_proxy_url("ws://pleiades.invalid/pleiades/worker/ws") == "http://plain.invalid:3128"


def test_no_proxy_and_unsupported_scheme_mean_direct(env):
    env.setenv("HTTPS_PROXY", "http://proxy.invalid:3128")
    env.setenv("NO_PROXY", "pleiades.invalid")
    assert proxy.server_proxy_url("https://pleiades.invalid:4001") is None
    env.delenv("NO_PROXY")
    env.setenv("HTTPS_PROXY", "socks5://proxy.invalid:1080")
    assert proxy.server_proxy_url("https://pleiades.invalid:4001") is None
    assert proxy.server_proxy_url("not a url") is None


def test_force_loopback_no_proxy_keeps_entries_and_is_idempotent(env):
    env.setenv("NO_PROXY", "intranet.invalid, 127.0.0.1")
    first = proxy.force_loopback_no_proxy()
    assert first.split(",") == ["intranet.invalid", "127.0.0.1", "localhost", "::1"]
    assert proxy.force_loopback_no_proxy() == first


def test_loopback_server_and_runtime_bypass_the_proxy(env):
    env.setenv("HTTPS_PROXY", "http://proxy.invalid:3128")
    env.setenv("HTTP_PROXY", "http://proxy.invalid:3128")
    proxy.force_loopback_no_proxy()
    assert proxy.server_proxy_url("http://127.0.0.1:4001") is None
    assert proxy.server_proxy_url("http://localhost:4001") is None
    with FakeOllamaServer(models=["m"]) as srv:
        report = validate_runtime_security("ollama", srv.base_url, check_proxy=True)
    assert report["safe_to_use"] is True and "proxy_in_environment" not in report["warnings"]


def test_register_goes_through_the_proxy_for_the_server(env):
    with RecordingProxy() as fake:
        env.setenv("HTTP_PROXY", fake.url)
        env.setenv("NO_PROXY", "")
        # This test is about proxy routing; the clear-text policy has its own tests.
        env.setattr(commands, "check_server_url", lambda *_a, **_k: None)
        code = commands.main(["register", "--server", "http://pleiades.invalid:4001", "--code", "pld_rc_abc", "--name", "box"])
    assert code == 0
    assert fake.requests == ["http://pleiades.invalid:4001/pleiades/worker/register"]
    assert state.load_config()["server_url"] == "http://pleiades.invalid:4001"
