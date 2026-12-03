"""Fake_Runtimes for worker tests (no GPU, no real Ollama/vLLM).

Two flavours:
- FakeOllamaRuntime / FakeVllmRuntime: in-process objects implementing LocalRuntime.
- FakeOllamaServer / FakeVllmServer: local HTTP stubs on 127.0.0.1 (ephemeral port)
  for exercising the real OllamaRuntime / VllmRuntime clients.
"""
import json
import sys
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
if str(ROOT / "pleiades-worker") not in sys.path:
    sys.path.insert(0, str(ROOT / "pleiades-worker"))
from app.runtime.base import GenParams, GenResult, RuntimeHealth  # noqa: E402


# ---------------------------------------------------------------- in-process fakes
class FakeRuntime:
    """Generic LocalRuntime fake. `up=False` makes probes fail."""

    name = "fake"

    def __init__(self, name=None, models=None, up=True, reply="ok"):
        if name:
            self.name = name
        self.models = list(models or [])
        self.up = up
        self.reply = reply
        self.base_url = f"http://127.0.0.1/{self.name}"
        self.calls = 0
        self.generate_calls: list[tuple[str, list, GenParams]] = []

    def health_check(self):
        return RuntimeHealth(ok=self.up, detail="ok" if self.up else "down")

    def list_models(self):
        self.calls += 1
        if not self.up:
            raise ConnectionError("down")
        return list(self.models)

    def generate(self, model, messages, params: GenParams):
        if not self.up:
            raise ConnectionError("down")
        self.generate_calls.append((model, messages, params))
        return GenResult(text=self.reply, raw={"model": model})


class FakeOllamaRuntime(FakeRuntime):
    def __init__(self, models=None, up=True, reply="ok"):
        super().__init__("ollama", models, up, reply)


class FakeVllmRuntime(FakeRuntime):
    def __init__(self, models=None, up=True, reply="ok"):
        super().__init__("vllm", models, up, reply)


# ---------------------------------------------------------------- HTTP stubs
class _FakeServer:
    """Threaded loopback HTTP server. Subclasses implement `route`."""

    def __init__(self, models=None, reply="ok", status=200):
        self.models = list(models or [])
        self.reply = reply
        self.status = status  # status returned by every endpoint (configurable)
        self.requests: list[dict] = []  # {method, path, headers, body}
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args):  # silence
                pass

            def _handle(self, method):
                length = int(self.headers.get("Content-Length") or 0)
                raw = self.rfile.read(length) if length else b""
                try:
                    body = json.loads(raw) if raw else None
                except ValueError:
                    body = None
                outer.requests.append(
                    {"method": method, "path": self.path, "headers": dict(self.headers), "body": body}
                )
                status, payload = outer.route(method, self.path, self.headers, body)
                data = json.dumps(payload).encode()
                self.send_response(status)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                self._handle("GET")

            def do_POST(self):
                self._handle("POST")

        self._httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)

    @property
    def base_url(self) -> str:
        return f"http://127.0.0.1:{self._httpd.server_address[1]}"

    def start(self):
        self._thread.start()
        return self

    def stop(self):
        self._httpd.shutdown()
        self._httpd.server_close()
        self._thread.join(timeout=5)

    def __enter__(self):
        return self.start()

    def __exit__(self, *exc):
        self.stop()

    def route(self, method, path, headers, body):  # pragma: no cover
        raise NotImplementedError


class FakeOllamaServer(_FakeServer):
    """GET /api/tags, POST /api/chat."""

    def route(self, method, path, headers, body):
        if self.status != 200:
            return self.status, {"error": "configured failure"}
        if method == "GET" and path == "/api/tags":
            return 200, {"models": [{"name": m} for m in self.models]}
        if method == "POST" and path == "/api/chat":
            return 200, {"model": (body or {}).get("model"), "message": {"role": "assistant", "content": self.reply}, "done": True}
        return 404, {"error": "not found"}


class FakeVllmServer(_FakeServer):
    """GET /v1/models, POST /v1/chat/completions. Enforces `Authorization: Bearer <api_key>` when api_key is set."""

    def __init__(self, models=None, reply="ok", status=200, api_key=None, reasoning_content=None):
        super().__init__(models, reply, status)
        self.api_key = api_key
        self.reasoning_content = reasoning_content

    def route(self, method, path, headers, body):
        if self.api_key is not None and headers.get("Authorization") != f"Bearer {self.api_key}":
            return 401, {"error": "unauthorized"}
        if self.status != 200:
            return self.status, {"error": "configured failure"}
        if method == "GET" and path == "/v1/models":
            return 200, {"object": "list", "data": [{"id": m, "object": "model"} for m in self.models]}
        if method == "POST" and path == "/v1/chat/completions":
            message = {"role": "assistant", "content": self.reply}
            if self.reasoning_content is not None:
                message["reasoning_content"] = self.reasoning_content
            return 200, {"model": (body or {}).get("model"), "choices": [{"index": 0, "message": message}]}
        return 404, {"error": "not found"}
