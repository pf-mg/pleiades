"""End-to-end check of the Pleiades provider on the local stack, with a fake worker.

Registers a throwaway worker in the local database, connects it to the worker port over WebSocket and
answers every job with a known text through a fake runtime. Then it calls ``POST /v1/chat/completions`` on
the client port, with and without streaming, and compares what arrives with what the runtime generated.
It also closes a streaming request halfway and checks that the worker receives ``cancel``.

Prerequisites: the local stack is up (``deploy/docker-compose.yml``) and the gateway was started with
``PLEIADES_ROCKET_WEB_SERVICE_KEY`` and ``PLEIADES_ROCKET_WEB_ADDRESSES`` set. The service key is read from
the environment variable ``PLEIADES_E2E_SERVICE_KEY`` or from the file made by ``scripts/e2e-stack.py up``. Run it with the project virtual environment:

    uv run --no-project python scripts/e2e-fake-worker.py
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import time
from pathlib import Path
from urllib.parse import quote

import httpx
import websockets
from sqlalchemy import create_engine, text

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from e2e_common import service_key as e2e_service_key  # noqa: E402
from server.database import sqlalchemy_url  # noqa: E402
from server.workers.registry import PostgresWorkerStore, WorkerRegistry  # noqa: E402

MODEL = "e2e-fake-model"
ANSWER = ["The ", "fake ", "runtime ", "says ", "hello ", "to ", "Pleiades."]
REASONING = ["Thinking ", "about ", "the ", "answer."]
EMAIL = "e2e-user"
FAKE_VRAM_GB = 8
# Models of the fit and offload checks.
OFFLOAD_MODEL = "e2e-offload-model"
HUGE_MODEL = "e2e-huge-model"
FIT_EMAIL = "e2e-user-fit"
REQUIRED_VRAM_GB = {MODEL: 4, OFFLOAD_MODEL: 4, HUGE_MODEL: FAKE_VRAM_GB * 10}


from e2e_common import wait_for_stack  # noqa: E402


def read_env() -> dict[str, str]:
    values = {}
    for line in (ROOT / "deploy" / ".env").read_text(encoding="utf-8").splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            key, _, value = line.partition("=")
            values[key.strip()] = value.strip().strip('"').strip("'")
    return values


class FakeWorker:
    """A fake Worker_Agent.

    ``models`` are the models it announces; the ones in ``offload`` fail every job with ``model_offloaded``
    (what the real agent does when Ollama keeps part of the weights in RAM, residency < 1). ``ready`` holds
    the ``ready`` message back until the event is set, so the worker stays paused and takes no job.
    """

    def __init__(
        self,
        url: str,
        token: str,
        models: tuple[str, ...] = (MODEL,),
        offload: tuple[str, ...] = (),
        ready: asyncio.Event | None = None,
    ) -> None:
        self.url, self.token = url, token
        self.models, self.offload, self.ready = models, set(offload), ready
        self.assigned: list[dict] = []
        self.cancelled: list[str] = []
        self.slow = False

    async def run(self) -> None:
        hello = {
            "type": "hello",
            "capabilities": ["model_push", "auto_update", "timed_pause"],
            "version": "e2e",
            "runtimes": ["ollama"],
            "models": [{"name": m, "runtime": "ollama", "loaded": True, "max_concurrency": 2} for m in self.models],
            "security": {"runtimes": {"ollama": {"ok": True, "issues": []}}},
            "mode": "strict",
            "hardware": {"gpus": [{"name": "Fake GPU", "vram_total_gb": FAKE_VRAM_GB, "vram_free_gb": FAKE_VRAM_GB}]},
        }
        async with websockets.connect(self.url, additional_headers={"Authorization": f"Bearer {self.token}"}) as ws:
            await ws.send(json.dumps(hello))
            beat = asyncio.create_task(self._heartbeat(ws))
            jobs: dict[str, asyncio.Task] = {}
            if self.ready is None:
                await ws.send(json.dumps({"type": "ready", "capacity": 2}))
            else:
                jobs["ready"] = asyncio.create_task(self._send_ready(ws))
            try:
                async for raw in ws:
                    message = json.loads(raw)
                    if message["type"] == "assign":
                        self.assigned.append(message)
                        if message.get("model") in self.offload:
                            error = {
                                "type": "error",
                                "job_id": message["job_id"],
                                "code": "model_offloaded",
                                "message": "The model did not fit entirely in GPU memory.",
                                "retryable": True,
                            }
                            await ws.send(json.dumps(error))
                            continue
                        jobs[message["job_id"]] = asyncio.create_task(self._generate(ws, message))
                    elif message["type"] == "cancel":
                        self.cancelled.append(message["job_id"])
                        task = jobs.pop(message["job_id"], None)
                        if task:
                            task.cancel()
            finally:
                beat.cancel()
                for pending in jobs.values():
                    pending.cancel()

    async def _send_ready(self, ws) -> None:
        await self.ready.wait()
        await ws.send(json.dumps({"type": "ready", "capacity": 2}))

    async def _heartbeat(self, ws) -> None:
        while True:
            await asyncio.sleep(5)
            await ws.send(json.dumps({"type": "heartbeat"}))

    async def _generate(self, ws, job: dict) -> None:
        seq = 0
        for part in REASONING:
            await ws.send(json.dumps({"type": "chunk", "job_id": job["job_id"], "seq": seq, "reasoning_delta": part}))
            seq += 1
        for part in ANSWER:
            await ws.send(json.dumps({"type": "chunk", "job_id": job["job_id"], "seq": seq, "delta": part}))
            seq += 1
            await asyncio.sleep(1.0 if self.slow else 0.05)
        usage = {"prompt_tokens": 11, "completion_tokens": len(ANSWER)}
        await ws.send(json.dumps({"type": "done", "job_id": job["job_id"], "finish_reason": "stop", "usage": usage}))


def check(condition: bool, label: str) -> None:
    print(("ok   " if condition else "FAIL ") + label)
    if not condition:
        raise SystemExit(1)


async def wait_for_model(client: httpx.AsyncClient, headers: dict[str, str]) -> None:
    deadline = time.monotonic() + 60
    while time.monotonic() < deadline:
        response = await client.get("/v1/models", headers=headers)
        if response.status_code == 200 and any(m.get("id") == MODEL for m in response.json().get("data", [])):
            return
        await asyncio.sleep(2)
    check(False, "the model appears in /v1/models")


def seed_models(engine) -> None:
    """Make the fake models ``available`` with a VRAM figure, so the Gateway can compute their Fit_Status (5.1 to 5.3)."""
    with engine.begin() as conn:
        for model, vram in REQUIRED_VRAM_GB.items():
            conn.execute(
                text(
                    'INSERT INTO "pleiades"."models" (model, state, updated_by) VALUES (:m, \'available\', \'e2e\') '
                    "ON CONFLICT (model) DO UPDATE SET state = 'available'"
                ),
                {"m": model},
            )
            conn.execute(
                text(
                    'INSERT INTO "pleiades"."model_profiles" (model, vram_gb, updated_by) '
                    "VALUES (:m, CAST(:v AS jsonb), 'e2e') ON CONFLICT (model) DO UPDATE SET vram_gb = EXCLUDED.vram_gb"
                ),
                {"m": model, "v": json.dumps({"ollama": vram})},
            )


def drop_models(engine) -> None:
    with engine.begin() as conn:
        for model in REQUIRED_VRAM_GB:
            conn.execute(text('DELETE FROM "pleiades"."model_profiles" WHERE model = :m'), {"m": model})
            conn.execute(text('DELETE FROM "pleiades"."models" WHERE model = :m'), {"m": model})


async def offload_retry_and_too_large(client: httpx.AsyncClient, engine, registry, ws_url: str, headers: dict[str, str]) -> None:
    """7.5: a job that fails with ``model_offloaded`` is retried on another worker. 5.5: a ``too_large`` model is never routed."""
    names = ("e2e-fake-offload-worker", "e2e-fake-second-worker")
    with engine.begin() as conn:
        for name in names:
            conn.execute(text('DELETE FROM "pleiades"."workers" WHERE name = :n'), {"n": name})
    first_reg = await registry.register((await registry.create_code("e2e")).code, names[0])
    second_reg = await registry.register((await registry.create_code("e2e")).code, names[1])
    go = asyncio.Event()
    # The first worker offloads OFFLOAD_MODEL. The second one serves it but stays paused until the first has failed,
    # so the job goes to the first worker. HUGE_MODEL needs ten times the VRAM of both workers.
    offloading = FakeWorker(ws_url, first_reg.token, models=(OFFLOAD_MODEL, HUGE_MODEL), offload=(OFFLOAD_MODEL,))
    serving = FakeWorker(ws_url, second_reg.token, models=(OFFLOAD_MODEL, HUGE_MODEL), ready=go)
    tasks = [asyncio.create_task(offloading.run()), asyncio.create_task(serving.run())]
    for task in tasks:
        task.add_done_callback(report_crash)
    fit_headers = {**headers, "x-openwebui-user-email": FIT_EMAIL}
    try:
        def fit_rows() -> dict[tuple[str, str], str]:
            with engine.connect() as conn:
                rows = conn.execute(
                    text(
                        'SELECT w.name, m.model, m.fit_status FROM "pleiades"."worker_models" m '
                        'JOIN "pleiades"."workers" w ON w.id = m.worker_id WHERE w.name = ANY(:n) AND m.model IN (:a, :b)'
                    ),
                    {"n": list(names), "a": OFFLOAD_MODEL, "b": HUGE_MODEL},
                )
                return {(r.name, r.model): r.fit_status for r in rows}

        expected = {(n, m): s for n in names for m, s in ((OFFLOAD_MODEL, "fits"), (HUGE_MODEL, "too_large"))}
        deadline = time.monotonic() + 60
        while fit_rows() != expected and time.monotonic() < deadline:
            await asyncio.sleep(1)
        check(fit_rows() == expected, f"fit status: {OFFLOAD_MODEL} fits and {HUGE_MODEL} is too_large on both workers ({fit_rows()})")

        # 7.5: the first attempt goes to the offloading worker, which fails it; the retry goes to the second worker.
        body = {"model": OFFLOAD_MODEL, "messages": [{"role": "user", "content": "hello"}]}
        request = asyncio.create_task(client.post("/v1/chat/completions", headers=fit_headers, json=body))
        deadline = time.monotonic() + 30
        while not offloading.assigned and time.monotonic() < deadline:
            await asyncio.sleep(0.2)
        check(len(offloading.assigned) == 1, "the first attempt goes to the worker that reports model_offloaded")
        check(not serving.assigned, "the paused second worker got nothing yet")
        go.set()
        reply = await request
        check(reply.status_code == 200, f"the retried job answers 200 (got {reply.status_code} {reply.text[:200]})")
        check(reply.json()["choices"][0]["message"]["content"] == "".join(ANSWER), "the answer comes from the second worker")
        check(len(serving.assigned) == 1 and serving.assigned[0]["job_id"] == offloading.assigned[0]["job_id"], "the same job was retried on the second worker")
        check(len(offloading.assigned) == 1, "the worker that reported model_offloaded did not get the job again")
        with engine.connect() as conn:
            states = [r[0] for r in conn.execute(text('SELECT state FROM "pleiades"."jobs" WHERE email = :e'), {"e": FIT_EMAIL})]
        check(states == ["done"], f"one job, done ({states})")

        # 5.5: a too_large model is never routed, although both workers announce it and are ready.
        assigned_before = (len(offloading.assigned), len(serving.assigned))
        huge = {"model": HUGE_MODEL, "messages": [{"role": "user", "content": "hello"}]}
        try:
            reply = await client.post("/v1/chat/completions", headers=fit_headers, json=huge, timeout=8)
            outcome = f"answered {reply.status_code}"
            check(reply.status_code != 200, f"a too_large model is not answered ({outcome})")
        except httpx.TimeoutException:
            pass  # kept waiting in the queue: also fine, as long as nothing is routed
        await asyncio.sleep(2)
        check((len(offloading.assigned), len(serving.assigned)) == assigned_before, "a too_large model is never assigned to a worker")
        with engine.connect() as conn:
            states = [
                r[0]
                for r in conn.execute(
                    text('SELECT state FROM "pleiades"."jobs" WHERE email = :e AND model = :m'), {"e": FIT_EMAIL, "m": HUGE_MODEL}
                )
            ]
        check(not any(s in ("running", "assigned", "done") for s in states), f"no job of the too_large model ran ({states})")
    finally:
        for task in tasks:
            task.cancel()
        go.set()
        with engine.begin() as conn:
            for name in names:
                conn.execute(text('DELETE FROM "pleiades"."workers" WHERE name = :n'), {"n": name})
            conn.execute(text('DELETE FROM "pleiades"."jobs" WHERE email = :e'), {"e": FIT_EMAIL})
            conn.execute(text('DELETE FROM "pleiades"."usage" WHERE email = :e'), {"e": FIT_EMAIL})


def report_crash(task: asyncio.Task) -> None:
    if not task.cancelled() and task.exception() is not None:
        print(f"fake worker stopped: {task.exception()!r}")


# ---------------------------------------------------------------------------------------------------------------------
# Model push and removal (spec worker-model-push-and-panel, tasks 9.5 and 9.6)
#
#     uv run --with "litellm[proxy]" python scripts/e2e-fake-worker.py --local
#
# The real Worker_Agent (``worker/cli/agent.py``) runs against a fake Ollama (``/api/tags``, ``/api/pull``,
# ``/api/copy``, ``/api/delete``, ``/api/ps``, ``/api/generate``, ``/api/chat``). The real Gateway pieces (``WorkerHub``,
# ``ModelPushService`` and the admin routes) run in this process on a loopback port with in-memory stores, and the
# Registry_Reader reads a fake registry server. Nothing needs Docker, a GPU or the network.
# ---------------------------------------------------------------------------------------------------------------------
import threading  # noqa: E402
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer  # noqa: E402

GIB = 1024**3
MIRROR = "mirror.e2e.test:5000"  # the Registry_Mirror the Gateway announces; the fake registry answers for it
DISK_FREE = 100 * GIB
SMALL, SLOW, STALL, RESUME, HUGE, BIG_DISK = (
    "e2e-push-small",
    "e2e-push-slow",
    "e2e-push-stall",
    "e2e-push-resume",
    "e2e-push-huge",
    "e2e-push-bigdisk",
)
REGISTRY_LAYER_BYTES = {BIG_DISK: 120 * GIB}  # every other model has a 5 GB layer
HUGE_VRAM_GB = 80.0


def base_name(pulled: str) -> str:
    """``mirror/library/name:tag`` or ``name:tag`` -> ``name``."""
    parts = pulled.split("/")
    if len(parts) > 1 and ("." in parts[0] or ":" in parts[0]):
        parts = parts[1:]
    if parts[0] == "library":
        parts = parts[1:]
    return "/".join(parts).split(":")[0]


class FakeOllama(ThreadingHTTPServer):
    """A fake Ollama. How a pull behaves depends on the model name (see the constants above)."""

    def __init__(self) -> None:
        super().__init__(("127.0.0.1", 0), self.Handler)
        self.models: dict[str, int] = {"preinstalled:latest": 1_000}
        self.loaded: set[str] = set()
        self.pulls: list[str] = []
        self.deleted: list[str] = []
        self.unloaded: list[str] = []
        self.closed_pulls = 0  # pulls the client closed before the end (cancel, stall, disconnect)
        self.partial: dict[str, int] = {}  # bytes Ollama keeps of an interrupted pull
        self.resumed_from: dict[str, int] = {}
        self.chat_hold = 30.0
        threading.Thread(target=self.serve_forever, daemon=True).start()

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.server_port}"

    @staticmethod
    def tagged(name: str) -> str:
        return name if ":" in name else f"{name}:latest"

    def script(self, model: str, start: int) -> list[tuple[float, int]]:
        """``(pause, bytes done)`` steps of a pull of ``model`` of 1000 bytes, from ``start``."""
        steps = {SMALL: 12, SLOW: 400, RESUME: 40, HUGE: 3, BIG_DISK: 3}.get(model, 3)
        pause = {SMALL: 0.2, SLOW: 0.1, RESUME: 0.15}.get(model, 0.15)
        done = [(pause, min(1000, int(1000 * (i + 1) / steps))) for i in range(steps)]
        return [step for step in done if step[1] > start]

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args) -> None:
            pass

        def _json(self, status: int, body: dict) -> None:
            raw = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def _body(self) -> dict:
            length = int(self.headers.get("Content-Length") or 0)
            return json.loads(self.rfile.read(length)) if length else {}

        def do_GET(self) -> None:
            ollama = self.server
            if self.path == "/api/ps":
                return self._json(200, {"models": [{"name": n, "size": 100, "size_vram": 100} for n in sorted(ollama.loaded)]})
            self._json(200, {"models": [{"name": n, "size": size} for n, size in ollama.models.items()]})

        def do_DELETE(self) -> None:
            ollama, name = self.server, self.server.tagged(self._body()["model"])
            if ollama.models.pop(name, None) is None:
                return self._json(404, {"error": "model not found"})
            ollama.deleted.append(name)
            ollama.loaded.discard(name)
            self._json(200, {})

        def do_POST(self) -> None:
            ollama, body = self.server, self._body()
            if self.path == "/api/generate":
                if body.get("keep_alive") == 0:
                    ollama.unloaded.append(body["model"])
                    ollama.loaded.discard(body["model"])
                else:
                    ollama.loaded.add(ollama.tagged(body["model"]))
                return self._json(200, {"done": True})
            if self.path == "/api/copy":
                ollama.models[ollama.tagged(body["destination"])] = ollama.models[ollama.tagged(body["source"])]
                return self._json(200, {})
            if self.path == "/api/chat":
                return self._chat(body)
            self._pull(body["model"])

        def _chat(self, body: dict) -> None:
            ollama = self.server
            ollama.loaded.add(ollama.tagged(body["model"]))
            self.send_response(200)
            self.end_headers()
            try:
                deadline = time.monotonic() + ollama.chat_hold
                while time.monotonic() < deadline:
                    self.wfile.write(json.dumps({"message": {"content": "x"}, "done": False}).encode() + b"\n")
                    self.wfile.flush()
                    time.sleep(0.2)
                self.wfile.write(json.dumps({"message": {"content": ""}, "done": True}).encode() + b"\n")
            except OSError:
                pass

        def _pull(self, pulled: str) -> None:
            ollama, model = self.server, base_name(pulled)
            ollama.pulls.append(pulled)
            self.send_response(200)
            self.end_headers()
            digest = "sha256:" + "c" * 64
            start = ollama.partial.get(model, 0)
            if start:
                ollama.resumed_from[model] = start
            try:
                self._line({"status": "pulling manifest"})
                if model == STALL:
                    self._line({"status": "pulling c", "digest": digest, "total": 1000, "completed": 100})
                    while True:  # no progress from now on, only keep-alive blank lines
                        time.sleep(0.2)
                        self.wfile.write(b"\n")
                        self.wfile.flush()
                for pause, done in ollama.script(model, start):
                    time.sleep(pause)
                    ollama.partial[model] = done
                    self._line({"status": "pulling c", "digest": digest, "total": 1000, "completed": done})
                ollama.models[ollama.tagged(pulled)] = 4096
                ollama.partial.pop(model, None)
                self._line({"status": "success"})
            except OSError:
                ollama.closed_pulls += 1

        def _line(self, data: dict) -> None:
            self.wfile.write(json.dumps(data).encode() + b"\n")
            self.wfile.flush()


class FakeRegistry(ThreadingHTTPServer):
    """A fake model registry (``/v2/<namespace>/<name>/manifests/<tag>`` and the config blob)."""

    CONFIG_DIGEST = "sha256:" + "a" * 64

    def __init__(self) -> None:
        super().__init__(("127.0.0.1", 0), self.Handler)
        self.requests: list[str] = []
        threading.Thread(target=self.serve_forever, daemon=True).start()

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args) -> None:
            pass

        def do_GET(self) -> None:
            self.server.requests.append(self.path)
            parts = self.path.split("/")  # "", v2, namespace, name, manifests|blobs, tag|digest
            name = parts[3] if len(parts) > 5 else ""
            if parts[4:5] == ["manifests"]:
                if name == "e2e-missing":
                    return self._send(404, {})
                size = REGISTRY_LAYER_BYTES.get(name, 5 * 10**9)
                layer = {"mediaType": "application/vnd.ollama.image.model", "digest": "sha256:" + "b" * 64, "size": size}
                return self._send(200, {"config": {"digest": FakeRegistry.CONFIG_DIGEST, "size": 487}, "layers": [layer]})
            self._send(200, {"model_type": "8.2B", "file_type": "Q4_K_M"})

        def _send(self, status: int, body: dict) -> None:
            raw = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)


class FakeClock:
    """The clock of the Pause_State store. It starts at the real time and moves only when a scenario advances it."""

    def __init__(self) -> None:
        from datetime import datetime, timezone

        self.now = datetime.now(timezone.utc)

    def __call__(self):
        return self.now

    def advance(self, **delta: float) -> None:
        from datetime import timedelta

        self.now += timedelta(**delta)


class LocalGateway:
    """The Gateway pieces of the push and of the timed pause, on a loopback port in a thread with its own event loop."""

    def __init__(self, registry_port: int) -> None:
        import httpx as _httpx
        import uvicorn
        from fastapi import FastAPI

        from server.audit import MemoryAuditLog
        from server.errors import install_error_handlers
        from server.governance.allocation import MemoryAllocationStore
        from server.governance.catalog import CatalogService, MemoryCatalogStore
        from server.workers.hub import MemoryWorkerStateStore, WorkerHub, build_router, catalog_policy_provider
        from server.workers.model_operations import MemoryModelOperationStore
        from server.workers.model_push import ModelPushService, PushSettings
        from server.workers.model_push_routes import build_router as build_push_router
        from server.workers.model_registry import MetadataCache, RegistryReader
        from server.workers.pause_routes import PauseService
        from server.workers.pause_routes import build_admin_router as build_pause_admin_router
        from server.workers.pause_routes import build_worker_router as build_pause_worker_router
        from server.workers.registry import MemoryWorkerStore, WorkerRegistry

        class ToFakeRegistry(_httpx.AsyncBaseTransport):
            """The reader asks ``https://<mirror>/...``. This sends the request to the fake registry on loopback."""

            def __init__(self) -> None:
                self._inner = _httpx.AsyncHTTPTransport()

            async def handle_async_request(self, request):
                request.url = request.url.copy_with(scheme="http", host="127.0.0.1", port=registry_port)
                return await self._inner.handle_async_request(request)

        self.audit = MemoryAuditLog()
        self.registry = WorkerRegistry(MemoryWorkerStore())
        self.clock = FakeClock()
        self.store = MemoryWorkerStateStore(clock=self.clock)
        self.ops = MemoryModelOperationStore()
        self.catalog_store = MemoryCatalogStore()
        self.catalog = CatalogService(self.catalog_store, self.audit)
        self.allocations = MemoryAllocationStore()
        self.hub = WorkerHub(
            self.registry, self.store, heartbeat_interval=15, audit=self.audit,
            policy_provider=catalog_policy_provider(self.catalog, registry_mirror=MIRROR),
        )  # fmt: skip
        reader = RegistryReader(_httpx.AsyncClient(transport=ToFakeRegistry()), MetadataCache(), mirror=MIRROR)
        self.service = ModelPushService(
            self.store, self.ops, self.hub, reader, self.catalog, self.allocations,
            settings=PushSettings(storage_reserve_bytes=10 * GIB), audit=self.audit,
        )  # fmt: skip
        self.hub.attach_model_operations(self.service)
        self.pause = PauseService(self.store, self.hub.pause_changed, audit=self.audit)
        app = FastAPI()
        app.include_router(build_router(self.hub))
        app.include_router(build_pause_worker_router(self.registry, self.pause))
        app.include_router(build_pause_admin_router(self.pause, admin_dependency=lambda: "e2e-admin"))
        app.include_router(build_push_router(reader, curated=lambda: [], admin_dependency=lambda: "e2e-admin", service=self.service))
        install_error_handlers(app)
        self.server = uvicorn.Server(uvicorn.Config(app, host="127.0.0.1", port=0, log_level="warning"))
        self.loop: asyncio.AbstractEventLoop | None = None
        self._thread = threading.Thread(target=self._run, daemon=True)

    def _run(self) -> None:
        self.loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self.loop)

        async def serve() -> None:
            sweeper = asyncio.create_task(self.hub.run())
            try:
                await self.server.serve()
            finally:
                sweeper.cancel()

        self.loop.run_until_complete(serve())

    def start(self) -> None:
        self._thread.start()
        deadline = time.monotonic() + 20
        while not (self.server.started and self.server.servers) and time.monotonic() < deadline:
            time.sleep(0.05)
        check(bool(self.server.started), "the local gateway listens on a loopback port")

    @property
    def port(self) -> int:
        return self.server.servers[0].sockets[0].getsockname()[1]

    def call(self, coroutine):
        return asyncio.run_coroutine_threadsafe(coroutine, self.loop).result(30)

    def stop(self) -> None:
        self.server.should_exit = True
        self._thread.join(15)


class LocalWorker:
    """The real Worker_Agent in a thread, on a fake Ollama. Its hardware is a fixed fake: 8 GB of VRAM and ``DISK_FREE``."""

    def __init__(self, gateway: LocalGateway, ollama: FakeOllama, token: str, worker_id: str) -> None:
        from cli import agent as agent_module

        agent_module.server_proxy_url = lambda url: None  # a proxy of the machine must not carry loopback traffic
        settings = agent_module.RuntimeSettings(ollama_url=ollama.url, vllm_url="http://127.0.0.1:9", runtime="ollama")
        self.agent = agent_module.Agent(f"http://127.0.0.1:{gateway.port}", token, "e2e-push-worker", settings, worker_id)
        self.agent._status = lambda connected: None

        async def hardware() -> dict:
            return {"gpus": [{"name": "Fake GPU", "vram_total_gb": 8, "vram_free_gb": 8}], "cpu_threads": 4, "ram_total_gb": 16, "disk_free_bytes": DISK_FREE}

        self.agent._hardware = hardware
        self.agent._model_ops._disk_free = lambda: DISK_FREE
        self.loop: asyncio.AbstractEventLoop | None = None
        self._thread = threading.Thread(target=self._run, daemon=True)

    def _run(self) -> None:
        self.loop = asyncio.new_event_loop()
        asyncio.set_event_loop(self.loop)
        try:
            self.loop.run_until_complete(self.agent.run())
        except Exception as exc:  # noqa: BLE001
            print(f"the worker agent stopped: {exc!r}")

    def start(self) -> None:
        self._thread.start()

    def stop(self) -> None:
        if self.loop is not None:
            self.loop.call_soon_threadsafe(self.agent.stop.set)
        self._thread.join(15)


def wait_until(condition, label: str, timeout: float = 30.0):
    deadline = time.monotonic() + timeout
    value = condition()
    while not value and time.monotonic() < deadline:
        time.sleep(0.1)
        value = condition()
    check(bool(value), label)
    return value


def local_main() -> None:
    import tempfile

    os.environ["PLEIADES_WORKER_HOME"] = tempfile.mkdtemp(prefix="pleiades-e2e-worker-")  # never the real state folder
    sys.path.insert(0, str(ROOT / "worker"))
    from server.governance.catalog import ModelProfile

    ollama, registry = FakeOllama(), FakeRegistry()
    gateway = LocalGateway(registry.server_port)
    gateway.start()
    worker = None
    try:
        registration = gateway.call(_register(gateway))
        worker_id = registration.worker.id
        gateway.call(gateway.catalog_store.insert_profile_if_absent(ModelProfile(HUGE, "e2e", vram_gb={"ollama": HUGE_VRAM_GB})))
        worker = LocalWorker(gateway, ollama, registration.token, worker_id)
        worker.start()
        wait_until(lambda: gateway.hub.is_connected(worker_id), "the real agent connects (its hello has the capabilities)")
        snapshot = gateway.call(gateway.store.snapshot(worker_id))
        check(
            snapshot is not None and {"model_push", "auto_update", "timed_pause"} <= set(snapshot.capabilities),
            "the Gateway stored the capabilities and the Agent_Version of the hello",
        )
        check(snapshot.hardware.get("disk_free_bytes") == DISK_FREE, "hardware.disk_free_bytes reached the Gateway")
        check(gateway.hub.installed_models(worker_id) == frozenset({"preinstalled:latest"}), "the Installed_Inventory of the hello reached the Gateway")
        wait_until(lambda: worker.agent.registry_mirror == MIRROR, "the policy gave the agent the Registry_Mirror")
        with httpx.Client(base_url=f"http://127.0.0.1:{gateway.port}/pleiades/admin/workers/{worker_id}", timeout=30) as admin:
            push_scenarios(gateway, ollama, registry, worker, worker_id, admin)
            worker = pause_scenarios(gateway, ollama, worker, worker_id, registration.token, admin)
    finally:
        if worker is not None:
            worker.stop()
        gateway.stop()
        ollama.shutdown()
        registry.shutdown()
    print("all local push and pause checks passed")


async def _register(gateway: LocalGateway):
    return await gateway.registry.register((await gateway.registry.create_code("e2e")).code, "e2e-push-worker")


def push_scenarios(gateway, ollama, registry, worker, worker_id, admin) -> None:
    def operations() -> list:
        return gateway.call(gateway.service.operations(worker_id))

    def operation(op_id: int):
        return next(o for o in operations() if o.id == op_id)

    def push(model: str, override: list[str] | None = None) -> httpx.Response:
        return admin.post("/model-push", json={"model": model, "override": override or []})

    def start(model: str, override: list[str] | None = None) -> int:
        reply = push(model, override)
        check(reply.status_code == 200 and reply.json()["status"] == "started", f"push of {model} starts ({reply.status_code} {reply.text[:160]})")
        return reply.json()["operation"]["id"]

    def settled(op_id: int, state: str, label: str, timeout: float = 30.0):
        wait_until(lambda: operation(op_id).state == state, label, timeout)
        return operation(op_id)

    # 1. a push shows progress, the model is installed under its plain reference, the Catalog learns it
    seen_bytes: list[tuple[int, int]] = []
    op_id = start(SMALL)
    wait_until(lambda: (seen_bytes.append((operation(op_id).bytes_done or 0, operation(op_id).bytes_total or 0)) or True) and seen_bytes[-1][0] > 0, "progress reaches the Gateway")
    done = settled(op_id, "completed", "the push completes")
    check(done.bytes_total == 1000 and 0 < (done.bytes_done or 0) <= 1000, f"bytes done and total were reported ({done.bytes_done}/{done.bytes_total})")
    check(ollama.pulls[-1] == f"{MIRROR}/library/{SMALL}", f"the agent pulled from the Registry_Mirror ({ollama.pulls[-1]})")
    check(f"{SMALL}:latest" in ollama.models and not any(n.startswith(MIRROR) for n in ollama.models), "the model is stored under its plain reference")
    check(f"{SMALL}:latest" in (gateway.hub.installed_models(worker_id) or ()), "the Installed_Inventory of the result reached the Gateway")
    state = gateway.call(gateway.catalog.state_of(SMALL))
    check(state is not None and state.value == "pending_approval", "the Catalog registered the pushed model as pending_approval")
    check(any(r.startswith("/v2/library/") for r in registry.requests), "the Gateway read the size from the fake registry")
    pulls = len(ollama.pulls)
    again = push(SMALL)
    check(again.status_code == 200 and again.json()["status"] == "already_installed" and len(ollama.pulls) == pulls, "a model that is installed is answered as already installed, with no download")

    # 2. cancel
    op_id = start(SLOW)
    wait_until(lambda: (operation(op_id).bytes_done or 0) > 0, "the slow push reports progress")
    closed = ollama.closed_pulls
    cancelled = admin.post(f"/model-push/{op_id}/cancel")
    check(cancelled.status_code == 200 and cancelled.json()["operation"]["state"] == "cancelled", f"cancel answers cancelled ({cancelled.status_code})")
    wait_until(lambda: ollama.closed_pulls > closed, "the agent closed the download")
    check(f"{SLOW}:latest" not in ollama.models and operation(op_id).state == "cancelled", "a cancelled push installs nothing and stays cancelled")

    # 3. stall: the agent stops a download that reports no progress
    worker.agent._model_ops._stall = 1.5
    op_id = start(STALL)
    stalled = settled(op_id, "failed", "a download without progress fails", timeout=20)
    check(stalled.result_code == "stalled", f"the failure code is stalled ({stalled.result_code})")
    worker.agent._model_ops._stall = 300.0

    # 4. disconnect and resume: the connection drops mid-download, the Gateway sends the push again on reconnect
    op_id = start(RESUME)
    wait_until(lambda: (operation(op_id).bytes_done or 0) > 0, "the push to resume reports progress")
    session = gateway.hub._sessions[worker_id]
    gateway.call(session.close(1011, "e2e disconnect"))
    wait_until(lambda: operation(op_id).state == "interrupted", "the Gateway marks the push interrupted when the connection drops", timeout=10)
    finished = settled(op_id, "completed", "the push resumes after the reconnect and completes", timeout=60)
    check(finished.retries == 1, f"the Gateway sent the push again once ({finished.retries})")
    check(ollama.resumed_from.get(RESUME, 0) > 0, f"Ollama continued the partial download ({ollama.resumed_from.get(RESUME)})")

    # 5. removal: busy (a job runs on the model), allocated, success
    wait_until(lambda: gateway.hub.is_connected(worker_id), "the worker is connected again")
    gateway.call(gateway.hub.send(worker_id, {"type": "policy", "models": [{"model": f"{SMALL}:latest", "state": "available"}], "registry_mirror": MIRROR}))
    wait_until(lambda: f"{SMALL}:latest" in worker.agent.policy, "the agent has a policy for the model")
    worker.agent._allocation = None
    gateway.call(gateway.hub.send(worker_id, {"type": "assign", "job_id": "e2e-busy-job", "model": f"{SMALL}:latest", "messages": [{"role": "user", "content": "hi"}], "params": {}}))
    wait_until(lambda: "e2e-busy-job" in worker.agent._jobs, "a job runs on the model")
    reply = admin.delete(f"/models/{SMALL}")
    check(reply.status_code in (200, 202), f"the removal is requested ({reply.status_code} {reply.text[:120]})")
    busy_id = reply.json()["operation"]["id"]
    busy = settled(busy_id, "failed", "the agent refuses to remove a model a job uses")
    check(busy.result_code == "model_busy" and f"{SMALL}:latest" in ollama.models, f"model_busy, nothing deleted ({busy.result_code})")
    gateway.call(gateway.hub.send(worker_id, {"type": "cancel", "job_id": "e2e-busy-job"}))
    wait_until(lambda: "e2e-busy-job" not in worker.agent._jobs, "the job ended")

    from server.governance.allocation import ACTIVE, Allocation

    gateway.call(gateway.allocations.replace(worker_id, [Allocation(worker_id, SMALL, "e2e", ACTIVE)]))
    refused = admin.delete(f"/models/{SMALL}")
    check(refused.status_code in (400, 409) and refused.json().get("error") == "model_allocated", f"an allocated model is refused ({refused.status_code} {refused.text[:120]})")
    gateway.call(gateway.allocations.replace(worker_id, []))
    reply = admin.delete(f"/models/{SMALL}")
    removed = settled(reply.json()["operation"]["id"], "completed", "the removal completes")
    check(f"{SMALL}:latest" not in ollama.models and f"{SMALL}:latest" in ollama.deleted, "the model left the disk")
    check(f"{SMALL}:latest" not in (gateway.hub.installed_models(worker_id) or ()), f"the Installed_Inventory no longer lists it ({removed.state})")
    absent = admin.delete(f"/models/{SMALL}")
    check(absent.status_code == 200 and absent.json().get("status") == "already_absent", f"an absent model is answered as already absent ({absent.text[:120]})")

    # 6. override: a model that does not fit the GPU needs the confirmation, then installs, and the audit keeps it
    preview = admin.post("/model-push/preflight", json={"model": HUGE}).json()
    check(preview["verdict"] == "override_required" and "too_large" in preview["pending_warnings"], f"the preflight asks for confirmation ({preview['verdict']})")
    needs = push(HUGE)
    check(needs.status_code in (400, 409) and needs.json().get("error") == "override_required", f"no override, no push ({needs.status_code})")
    pulls = len(ollama.pulls)
    op_id = start(HUGE, ["too_large"])
    huge = settled(op_id, "completed", "the confirmed push completes")
    check(huge.override and "too_large" in huge.warnings, f"the operation keeps the override and the warning ({huge.warnings})")
    event = next((e for e in gateway.audit.events if e.action == "worker.model_push_requested" and HUGE in str(e.details)), None)
    check(event is not None and "too_large" in str(event.details), "the audit event records the warning and the override")
    check(len(ollama.pulls) == pulls + 1, "exactly one download")

    # 7. refusals no override can lift: not enough disk and a cloud model, and nothing is sent to the worker
    pulls = len(ollama.pulls)
    for model, code in ((BIG_DISK, "insufficient_disk"), ("e2e-remote:cloud", "cloud_model")):
        reply = push(model, ["too_large", "no_gpu", "unknown_vram"])
        check(reply.status_code in (400, 409, 422) and reply.json().get("error") == code, f"{model} is refused with {code} even with an override ({reply.status_code} {reply.text[:120]})")
    check(len(ollama.pulls) == pulls, "the refused pushes reached no download")
    check(sum(o.state == "preflight_refused" for o in operations()) >= 2, "the refusals are kept as preflight_refused operations")


PAUSED_PUSH = "e2e-push-during-pause"


def pause_scenarios(gateway, ollama, worker, worker_id, token, admin):
    """Requirement 24 with the real agent: a 30-minute pause on a fake clock, expiry while the agent is off, restart
    persistence, early end by an Admin, an Admin pause on a worker with an Owner, and push, removal and update while paused.
    Returns the agent that is running at the end, so the caller can stop it.
    """
    from cli import state as worker_state

    owner = httpx.Client(base_url=f"http://127.0.0.1:{gateway.port}/pleiades/worker", headers={"Authorization": f"Bearer {token}"}, timeout=30)

    def capacity() -> int:
        return gateway.hub.capacity(worker_id)

    def restart() -> object:
        fresh = LocalWorker(gateway, ollama, token, worker_id)
        fresh.start()
        wait_until(lambda: gateway.hub.is_connected(worker_id), "the restarted agent connects")
        return fresh

    wait_until(lambda: capacity() > 0, "the agent takes jobs before any pause")
    # 1. a 30-minute pause: the Gateway sets the deadline, the agent stores it and reports capacity 0
    reply = owner.post("/pause", json={"duration_seconds": 1800})
    check(reply.status_code == 200 and reply.json()["remaining_seconds"] == 1800, f"the Owner pauses for 30 minutes ({reply.status_code} {reply.text[:120]})")
    wait_until(lambda: worker.agent._pause_active() and capacity() == 0, "the agent pauses by the pause_state and reports capacity 0")
    check(worker_state.load_pause().duration_seconds == 1800, "the agent stored the deadline of the Gateway")
    gateway.call(gateway.hub.send(worker_id, {"type": "assign", "job_id": "e2e-paused-job", "model": f"{SMALL}:latest", "messages": [], "params": {}}))
    wait_until(lambda: "e2e-paused-job" not in worker.agent._jobs and not worker.agent._jobs, "an assignment during the pause is refused with worker_paused")
    again = admin.post("/pause", json={"duration_seconds": 3600})
    check(again.status_code == 409 and again.json()["error"] == "already_paused", f"a second pause is refused ({again.status_code})")
    # 2. push, removal and update still work while paused
    started = admin.post("/model-push", json={"model": PAUSED_PUSH, "override": []})
    check(started.status_code == 200 and started.json()["status"] == "started", f"a Model_Push is accepted while paused ({started.status_code})")
    op_id = started.json()["operation"]["id"]
    wait_until(lambda: next(o for o in gateway.call(gateway.service.operations(worker_id)) if o.id == op_id).state == "completed", "the push completes while paused")
    check(f"{PAUSED_PUSH}:latest" in ollama.models, "the model was installed while paused")
    wait_until(lambda: not worker.agent._pull_lock.locked(), "the agent released its download lock")
    removal = admin.delete(f"/models/{PAUSED_PUSH}")
    check(removal.status_code in (200, 202), f"a Model_Removal is accepted while paused ({removal.status_code})")
    removal_id = removal.json()["operation"]["id"]
    wait_until(lambda: next(o for o in gateway.call(gateway.service.operations(worker_id)) if o.id == removal_id).state == "completed", "the removal completes while paused")
    check(f"{PAUSED_PUSH}:latest" not in ollama.models, "the model was removed while paused")
    check(worker.agent._update_blocked() is False, "an Auto_Update is not blocked by the pause")
    # 3. an Admin ends the pause early
    ended = admin.post("/resume")
    check(ended.status_code == 200 and ended.json()["ended"] is True, f"the Admin ends the pause early ({ended.status_code})")
    wait_until(lambda: not worker.agent._pause_active() and capacity() > 0 and worker_state.load_pause() is None, "the agent resumes without any action at the machine")
    # 4. an Admin pause: the Owner cannot end it
    reply = admin.post("/pause", json={"duration_seconds": 3600})
    check(reply.status_code == 200 and reply.json()["paused_by"] == "admin", f"the Admin pauses the worker ({reply.status_code})")
    refused = owner.post("/resume")
    check(refused.status_code == 409 and refused.json()["error"] == "pause_set_by_admin", f"the Owner cannot end an Admin pause ({refused.status_code})")
    check(admin.post("/resume").status_code == 200, "the Admin ends it")
    wait_until(lambda: capacity() > 0, "the worker takes jobs again")
    # 5. restart persistence: a pause survives a restart of the agent
    check(owner.post("/pause", json={"duration_seconds": 3600}).status_code == 200, "the Owner pauses for one hour")
    wait_until(lambda: worker.agent._pause_active() and capacity() == 0, "the agent is paused")
    worker.stop()
    wait_until(lambda: not gateway.hub.is_connected(worker_id), "the agent left")
    check(worker_state.load_pause() is not None, "the pause record stayed in the local state file")
    worker = restart()
    check(worker.agent._pause_active(), "the restarted agent is still paused")
    wait_until(lambda: capacity() == 0 and gateway.hub.is_connected(worker_id), "the restarted agent reports capacity 0")
    # 6. expiry while the agent is off: the sweep ends the pause on the Gateway and the agent follows it at the next connect
    worker.stop()
    wait_until(lambda: not gateway.hub.is_connected(worker_id), "the agent is off again")
    gateway.clock.advance(hours=2)
    wait_until(lambda: worker_id not in gateway.store.pauses, "the sweep ends the pause while the agent is off", timeout=20)
    expired = [e for e in gateway.audit.events if e.action == "worker.pause_expired"]
    check(bool(expired) and expired[-1].actor == "system" and expired[-1].target == worker_id, "worker.pause_expired is audited with the actor system")
    worker = restart()
    wait_until(lambda: not worker.agent._pause_active() and worker_state.load_pause() is None, "the agent drops its stored pause at the connect: the Gateway wins")
    wait_until(lambda: capacity() > 0, "the worker takes jobs again after the connect")
    # 7. an Admin pause on a worker with an Owner
    owned = gateway.call(_register_owned(gateway))
    from server.workers.hub import _Row

    gateway.store.rows.setdefault(owned.worker.id, _Row())
    reply = httpx.post(f"http://127.0.0.1:{gateway.port}/pleiades/admin/workers/{owned.worker.id}/pause", json={"duration_seconds": 28800}, timeout=30)
    check(reply.status_code == 200 and reply.json()["paused_by"] == "admin" and reply.json()["remaining_seconds"] == 28800, f"the Admin pauses a worker with an Owner ({reply.status_code})")
    over = httpx.post(f"http://127.0.0.1:{gateway.port}/pleiades/admin/workers/{owned.worker.id}/pause", json={"duration_seconds": 32400}, timeout=30)
    check(over.status_code == 400 and over.json()["error"] == "invalid_pause_duration", f"nine hours is refused ({over.status_code})")
    owner.close()
    return worker


async def _register_owned(gateway):
    code = await gateway.registry.create_code("e2e", owner_user_id="2e3f5a70-0000-4000-8000-0000000000aa")
    return await gateway.registry.register(code.code, "e2e-owned-worker")


async def main() -> None:
    env = read_env()
    wait_for_stack()
    service_key = e2e_service_key()
    port = env.get("PLEIADES_POSTGRES_PORT", "4002")
    database_url = f"postgresql://pleiades:{quote(env['PLEIADES_POSTGRES_PASSWORD'])}@localhost:{port}/pleiades"
    registry = WorkerRegistry(PostgresWorkerStore(database_url))
    cleanup = create_engine(sqlalchemy_url(database_url))
    with cleanup.begin() as conn:
        conn.execute(text('DELETE FROM "pleiades"."workers" WHERE name = \'e2e-fake-worker\''))
    cleanup.dispose()
    registration = await registry.register((await registry.create_code("e2e")).code, "e2e-fake-worker")
    engine = create_engine(sqlalchemy_url(database_url))
    ws_url = f"ws://localhost:{env.get('PLEIADES_WORKER_PORT', '4001')}/pleiades/worker/ws"
    seed_models(engine)
    worker = FakeWorker(ws_url, registration.token)
    task = asyncio.create_task(worker.run())
    task.add_done_callback(report_crash)
    headers = {"Authorization": f"Bearer {service_key}", "x-openwebui-user-email": EMAIL}
    try:
        async with httpx.AsyncClient(base_url=f"http://localhost:{env.get('PLEIADES_PORT', '4000')}", timeout=60) as client:
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline:
                with engine.begin() as conn:
                    if conn.execute(
                        text('UPDATE "pleiades"."models" SET state = \'available\' WHERE model = :m'), {"m": MODEL}
                    ).rowcount:
                        conn.execute(text('UPDATE "pleiades"."model_profiles" SET multiplier = 2.5 WHERE model = :m'), {"m": MODEL})
                        break
                await asyncio.sleep(1)
            await wait_for_model(client, headers)
            body = {"model": MODEL, "messages": [{"role": "user", "content": "hello"}], "temperature": 0.1}

            reply = await client.post("/v1/chat/completions", headers=headers, json=body)
            check(reply.status_code == 200, f"non streaming answers 200 (got {reply.status_code})")
            message = reply.json()["choices"][0]["message"]
            check(message["content"] == "".join(ANSWER), "non streaming content equals the runtime text")
            check(message.get("reasoning_content") == "".join(REASONING), "non streaming reasoning_content is passed")
            usage = reply.json()["usage"]
            check((usage["prompt_tokens"], usage["completion_tokens"]) == (11, len(ANSWER)), "non streaming usage is the real one")
            with engine.connect() as conn:
                multiplier = float(conn.execute(text('SELECT multiplier FROM "pleiades"."model_profiles" WHERE model = :m'), {"m": MODEL}).scalar_one())
            expected_weighted = (11 + len(ANSWER)) * multiplier
            check(usage.get("pleiades", {}).get("weighted_tokens") == expected_weighted, f"non streaming usage.pleiades.weighted_tokens is {expected_weighted} ({usage})")
            check(worker.assigned[-1]["params"].get("temperature") == 0.1, "request parameters reach the worker")
            check(worker.assigned[-1]["messages"][0]["content"] == "hello", "messages reach the worker")

            text_parts, reasoning_parts, usage_seen, finish, done = [], [], None, None, False
            async with client.stream("POST", "/v1/chat/completions", headers=headers, json={**body, "stream": True, "stream_options": {"include_usage": True}}
            ) as stream:
                check(stream.status_code == 200, "streaming answers 200")
                async for line in stream.aiter_lines():
                    if not line.startswith("data: "):
                        continue
                    if line == "data: [DONE]":
                        done = True
                        continue
                    chunk = json.loads(line[6:])
                    for choice in chunk.get("choices", []):
                        delta = choice.get("delta", {})
                        text_parts.append(delta.get("content") or "")
                        reasoning_parts.append(delta.get("reasoning_content") or "")
                        finish = choice.get("finish_reason") or finish
                    usage_seen = chunk.get("usage") or usage_seen
            check("".join(text_parts) == "".join(ANSWER), "streamed content equals the runtime text")
            check("".join(reasoning_parts) == "".join(REASONING), "streamed reasoning_content equals the runtime reasoning")
            check(finish == "stop" and done, "stream ends with finish_reason and [DONE]")
            check(
                usage_seen is not None and (usage_seen["prompt_tokens"], usage_seen["completion_tokens"]) == (11, len(ANSWER)),
                f"stream usage is the real one ({usage_seen})",
            )

            check(
                (usage_seen or {}).get("pleiades", {}).get("weighted_tokens") == expected_weighted,
                f"stream usage.pleiades.weighted_tokens is {expected_weighted} ({usage_seen})",
            )
            with engine.connect() as conn:
                rows = conn.execute(text('SELECT weight, weighted_tokens, input_tokens, output_tokens, local FROM "pleiades"."usage" WHERE email = :e ORDER BY id'), {"e": EMAIL}).all()
            check(
                len(rows) == 2 and all((float(r.weight), float(r.weighted_tokens), r.input_tokens, r.output_tokens, r.local) == (multiplier, expected_weighted, 11, len(ANSWER), False) for r in rows),
                f"two usage rows with the real tokens and the weight ({rows})",
            )

            worker.slow = True
            before = len(worker.assigned)
            async with client.stream("POST", "/v1/chat/completions", headers=headers, json={**body, "stream": True}) as stream:
                async for line in stream.aiter_lines():
                    if line.startswith("data: ") and "fake" in line:
                        break
            for _ in range(20):
                if worker.cancelled:
                    break
                await asyncio.sleep(0.5)
            print('cancelled after close:', worker.cancelled)
            check(len(worker.assigned) == before + 1 and len(worker.cancelled) == 1, "closing the client cancels the job on the worker")
            with engine.connect() as conn:
                states = [r[0] for r in conn.execute(text('SELECT state FROM "pleiades"."jobs" WHERE email = :e ORDER BY created_at'), {"e": EMAIL})]
            check(states == ["done", "done", "cancelled"], f"job states are {states}")

            task.cancel()  # the first fake worker leaves, so only the two workers of the next checks announce models
            await offload_retry_and_too_large(client, engine, registry, ws_url, headers)
    finally:
        task.cancel()
        drop_models(engine)
        with engine.begin() as conn:
            conn.execute(text('DELETE FROM "pleiades"."workers" WHERE name = \'e2e-fake-worker\''))
            conn.execute(text('DELETE FROM "pleiades"."jobs" WHERE email = :e'), {"e": EMAIL})
            conn.execute(text('DELETE FROM "pleiades"."usage" WHERE email = :e'), {"e": EMAIL})
        engine.dispose()


if __name__ == "__main__":
    if "--local" in sys.argv:
        local_main()  # the push and removal scenarios, with no Docker stack
    else:
        asyncio.run(main())
