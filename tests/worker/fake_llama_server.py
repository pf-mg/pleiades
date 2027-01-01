"""Fake ``llama-server``: a loopback HTTP server started from the real command line.

``FakeLlamaSpawner.spawn`` is injectable as ``LlamaCppAdapter(spawn=...)``. It reads
``--host``, ``--port``, ``--api-key`` and ``--ctx-size`` from the command, binds that
address and serves what llama-server serves: ``/health``, ``/props`` and
``/v1/chat/completions`` (SSE with ``reasoning_content``). Calls need the Bearer key
except ``/health``. The returned handle follows the ProcessHandle protocol; ``crash``
simulates the process dying.
"""
from __future__ import annotations

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer


def _arg(command: list[str], flag: str) -> str:
    return command[command.index(flag) + 1]


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"

    def log_message(self, *args):  # silence
        pass

    def _send_json(self, status: int, body: dict) -> None:
        data = json.dumps(body).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def _authorized(self) -> bool:
        return self.headers.get("Authorization") == f"Bearer {self.server.api_key}"  # type: ignore[attr-defined]

    def do_GET(self):  # noqa: N802
        srv = self.server
        srv.requests.append(("GET", self.path))  # type: ignore[attr-defined]
        if self.path == "/health":
            self._send_json(200, {"status": "ok"})
        elif self.path == "/props":
            if not self._authorized():
                return self._send_json(401, {"error": "unauthorized"})
            self._send_json(200, {"default_generation_settings": {"n_ctx": srv.ctx_size}})  # type: ignore[attr-defined]
        else:
            self._send_json(404, {"error": "not found"})

    def do_POST(self):  # noqa: N802
        srv = self.server
        length = int(self.headers.get("Content-Length") or 0)
        body = json.loads(self.rfile.read(length) or b"{}")
        srv.requests.append(("POST", self.path))  # type: ignore[attr-defined]
        srv.bodies.append(body)  # type: ignore[attr-defined]
        if self.path != "/v1/chat/completions":
            return self._send_json(404, {"error": "not found"})
        if not self._authorized():
            return self._send_json(401, {"error": "unauthorized"})
        events = [
            {"choices": [{"delta": {"reasoning_content": "think"}}]},
            {"choices": [{"delta": {"content": "hi"}}]},
            {"choices": [{"delta": {}, "finish_reason": "stop"}], "usage": {"prompt_tokens": 3, "completion_tokens": 2}},
        ]
        payload = "".join(f"data: {json.dumps(e)}\n\n" for e in events) + "data: [DONE]\n\n"
        data = payload.encode()
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)


class FakeLlamaProcess:
    """A ProcessHandle backed by an in-process HTTP server."""

    def __init__(self, pid: int, command: list[str]):
        self.pid, self.command, self.code = pid, command, None
        self.terminated = False
        self.httpd = ThreadingHTTPServer((_arg(command, "--host"), int(_arg(command, "--port"))), _Handler)
        self.httpd.daemon_threads = True
        self.httpd.api_key = _arg(command, "--api-key")  # type: ignore[attr-defined]
        self.httpd.ctx_size = int(_arg(command, "--ctx-size"))  # type: ignore[attr-defined]
        self.httpd.requests, self.httpd.bodies = [], []  # type: ignore[attr-defined]
        self.requests, self.bodies = self.httpd.requests, self.httpd.bodies  # type: ignore[attr-defined]
        self._thread = threading.Thread(target=self.httpd.serve_forever, daemon=True)
        self._thread.start()

    def _shutdown(self, code: int) -> None:
        if self.code is None:
            self.code = code
            self.httpd.shutdown()
            self.httpd.server_close()

    def poll(self):
        return self.code

    def terminate(self):
        self.terminated = True
        self._shutdown(0)

    def kill(self):
        self._shutdown(-9)

    def crash(self, code: int = 1):
        self._shutdown(code)

    def wait(self, timeout=None):
        return self.code


class FakeLlamaSpawner:
    def __init__(self):
        self.commands: list[list[str]] = []
        self.procs: list[FakeLlamaProcess] = []

    def spawn(self, command: list[str]) -> FakeLlamaProcess:
        proc = FakeLlamaProcess(1000 + len(self.procs), command)
        self.commands.append(command)
        self.procs.append(proc)
        return proc

    def close(self) -> None:
        for proc in self.procs:
            proc.kill()
