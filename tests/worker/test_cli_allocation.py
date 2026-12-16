"""Worker CLI ``allocation set`` and ``allocation show`` against a loopback fake server."""
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import pytest
from cli import commands, state

TOKEN = "pld_wk_" + "x" * 20


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("PLEIADES_WORKER_HOME", str(tmp_path / "state"))
    for var in ("HTTP_PROXY", "HTTPS_PROXY", "http_proxy", "https_proxy", "ALL_PROXY", "all_proxy"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("NO_PROXY", "127.0.0.1,localhost")


@pytest.fixture
def server():
    """Loopback HTTP server. ``server.reply`` is (status, json body); ``server.seen`` records the requests."""

    class Handler(BaseHTTPRequestHandler):
        def _handle(self):
            length = int(self.headers.get("content-length") or 0)
            raw = self.rfile.read(length) if length else b""
            srv.seen.append((self.command, self.path, self.headers.get("authorization"), json.loads(raw) if raw else None))
            status, body = srv.reply
            data = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("content-type", "application/json")
            self.send_header("content-length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        do_GET = do_PUT = do_POST = _handle

        def log_message(self, *args):
            pass

    srv = HTTPServer(("127.0.0.1", 0), Handler)
    srv.seen = []
    srv.reply = (200, {})
    thread = threading.Thread(target=srv.serve_forever, daemon=True)
    thread.start()
    state.save_token(TOKEN)
    state.save_config({"server_url": f"http://127.0.0.1:{srv.server_port}", "worker_id": "w1", "name": "box", "paused": False})
    yield srv
    srv.shutdown()
    srv.server_close()
    thread.join(timeout=5)


def test_allocation_set_sends_sorted_unique_models_and_prints_states(server, capsys):
    server.reply = (
        200,
        {
            "allocations": [{"model": "llama3", "state": "active"}, {"model": "qwen2", "state": "pending"}],
            "model_requests": ["mistral"],
        },
    )
    assert commands.main(["allocation", "set", " qwen2, llama3,,qwen2 "]) == 0
    assert server.seen == [("PUT", "/pleiades/worker/allocation", f"Bearer {TOKEN}", {"models": ["llama3", "qwen2"]})]
    out = capsys.readouterr().out
    assert "Allocation set: llama3 (active), qwen2 (pending)" in out
    assert "Waiting for an administrator: mistral" in out


def test_allocation_set_model_not_allowed(server, capsys):
    server.reply = (
        409,
        {"detail": {"code": "model_not_allowed", "message": "Model not allowed.", "refusals": [{"model": "bad", "code": "model_not_allowed"}]}},
    )
    assert commands.main(["allocation", "set", "bad"]) == 1
    err = capsys.readouterr().err
    assert "409: Model not allowed." in err
    assert "  bad: model_not_allowed" in err


def test_allocation_set_allocation_refused_shows_figures(server, capsys):
    server.reply = (
        409,
        {
            "detail": {
                "code": "allocation_refused",
                "reason": "allocation_refused",
                "message": "Does not fit.",
                "required_gb": 30,
                "available_gb": 24.5,
                "unknown_models": ["mystery"],
                "refusals": [{"model": "big", "reason": "too_large"}],
            }
        },
    )
    assert commands.main(["allocation", "set", "big,mystery"]) == 1
    err = capsys.readouterr().err
    assert "409: Does not fit." in err
    assert "  big: too_large" in err
    assert "  30 GB required, 24.5 GB available" in err
    assert "  mystery: no VRAM figure" in err


@pytest.mark.parametrize("argv", [["allocation", "set"], ["allocation", "set", " , ,"]])
def test_allocation_set_without_models_fails_before_any_request(server, capsys, argv):
    assert commands.main(argv) == 1
    assert "error:" in capsys.readouterr().err
    assert server.seen == []


def test_allocation_set_refuses_remote_http_without_sending_the_token(home, capsys):
    state.save_token(TOKEN)
    state.save_config({"server_url": "http://example.com:4001", "worker_id": "w1", "name": "box", "paused": False})
    assert commands.main(["allocation", "set", "llama3"]) == 1
    captured = capsys.readouterr()
    assert captured.err.startswith("error:")
    assert TOKEN not in captured.out + captured.err


def test_allocation_show_prints_fit_lines(server, capsys):
    server.reply = (
        200,
        {
            "active": ["llama3"],
            "pending": [],
            "fit": [
                {"model": "llama3", "status": "fits", "required_gb": 5.5, "usable_gb": 20, "residency": 0.5},
                {"model": "big", "status": "does_not_fit", "required_gb": 40, "usable_gb": None, "reason": "vram"},
            ],
        },
    )
    assert commands.main(["allocation", "show"]) == 0
    assert server.seen[0][:2] == ("GET", "/pleiades/worker/allocation")
    out = capsys.readouterr().out.splitlines()
    assert "Fit:" in out
    assert "  llama3: fits, required 5.5 GB, usable 20 GB, residency 50%" in out
    assert "  big: does_not_fit, required 40 GB, usable ?, vram" in out


def test_allocation_show_without_fit_says_none(server, capsys):
    server.reply = (200, {"active": [], "pending": []})
    assert commands.main(["allocation", "show"]) == 0
    assert "Fit: none" in capsys.readouterr().out
