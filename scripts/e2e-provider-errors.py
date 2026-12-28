"""End-to-end check that provider errors reach the client with the code and status of the error table.

A fake worker answers every job with a retryable ``runtime_unavailable`` error. The script releases the retry
delays, so after the first run and three retries the request ends with ``502 max_retries_exceeded`` in the OpenAI
error format. With ``E2E_JOB_TIMEOUT_SECONDS`` set to the value the gateway was started with (through
``PLEIADES_E2E_JOB_TIMEOUT_SECONDS``), a job the worker never answers ends with ``504 job_timed_out``.

Prerequisites: the local stack is up and the service key is in ``PLEIADES_E2E_SERVICE_KEY`` or in the file made
by ``scripts/e2e-stack.py up``. Run it with the project virtual environment:

    uv run --no-project python scripts/e2e-provider-errors.py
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

from e2e_common import read_env_file, wait_for_stack  # noqa: E402
from e2e_common import service_key as e2e_service_key  # noqa: E402
from server.database import sqlalchemy_url  # noqa: E402
from server.workers.registry import PostgresWorkerStore, WorkerRegistry  # noqa: E402

MODEL = "e2e-errors-model"
WORKER_NAME = "e2e-errors-worker"
EMAIL = "e2e-errors-user"


class FailingWorker:
    """Fails every job whose prompt is ``fail`` and never answers a job whose prompt is ``hang``."""

    def __init__(self, url: str, token: str) -> None:
        self.url, self.token = url, token
        self.assigned = 0

    async def run(self) -> None:
        hello = {
            "type": "hello",
            "capabilities": ["model_push", "auto_update", "timed_pause"],
            "version": "e2e",
            "runtimes": ["ollama"],
            "models": [{"name": MODEL, "runtime": "ollama", "loaded": True, "max_concurrency": 2}],
            "security": {"runtimes": {"ollama": {"ok": True, "issues": []}}},
            "mode": "strict",
            "hardware": {"gpus": [{"name": "Fake GPU", "vram_total_gb": 8, "vram_free_gb": 8}]},
        }
        async with websockets.connect(self.url, additional_headers={"Authorization": f"Bearer {self.token}"}) as ws:
            await ws.send(json.dumps(hello))
            await ws.send(json.dumps({"type": "ready", "capacity": 2}))
            beat = asyncio.create_task(self._heartbeat(ws))
            try:
                async for raw in ws:
                    message = json.loads(raw)
                    if message["type"] != "assign":
                        continue
                    self.assigned += 1
                    if message["messages"][0]["content"] == "fail":
                        error = {"type": "error", "job_id": message["job_id"], "code": "runtime_unavailable", "retryable": True}
                        await ws.send(json.dumps(error))
            finally:
                beat.cancel()

    async def _heartbeat(self, ws) -> None:
        while True:
            await asyncio.sleep(5)
            await ws.send(json.dumps({"type": "heartbeat"}))


def check(condition: bool, label: str) -> None:
    print(("ok   " if condition else "FAIL ") + label)
    if not condition:
        raise SystemExit(1)


async def release_retry_delays(engine) -> None:
    while True:
        with engine.begin() as conn:
            conn.execute(
                text('UPDATE "pleiades"."jobs" SET not_before = now() WHERE email = :e AND state = \'queued\''), {"e": EMAIL}
            )
        await asyncio.sleep(0.5)


def clean(engine) -> None:
    with engine.begin() as conn:
        conn.execute(text('DELETE FROM "pleiades"."workers" WHERE name = :n'), {"n": WORKER_NAME})
        conn.execute(text('DELETE FROM "pleiades"."jobs" WHERE email = :e'), {"e": EMAIL})
        conn.execute(text('DELETE FROM "pleiades"."usage" WHERE email = :e'), {"e": EMAIL})


async def main() -> None:
    env = read_env_file(ROOT / "deploy" / ".env")
    wait_for_stack()
    service_key = e2e_service_key()
    port = env.get("PLEIADES_POSTGRES_PORT", "4002")
    database_url = f"postgresql://pleiades:{quote(env['PLEIADES_POSTGRES_PASSWORD'])}@localhost:{port}/pleiades"
    engine = create_engine(sqlalchemy_url(database_url))
    clean(engine)
    registry = WorkerRegistry(PostgresWorkerStore(database_url))
    registration = await registry.register((await registry.create_code("e2e")).code, WORKER_NAME)
    worker = FailingWorker(f"ws://localhost:{env.get('PLEIADES_WORKER_PORT', '4001')}/pleiades/worker/ws", registration.token)
    tasks = [asyncio.create_task(worker.run()), asyncio.create_task(release_retry_delays(engine))]
    headers = {"Authorization": f"Bearer {service_key}", "x-openwebui-user-email": EMAIL}
    try:
        async with httpx.AsyncClient(base_url=f"http://localhost:{env.get('PLEIADES_PORT', '4000')}", timeout=180) as client:
            deadline = time.monotonic() + 60
            listed = False
            while time.monotonic() < deadline and not listed:
                with engine.begin() as conn:
                    conn.execute(text('UPDATE "pleiades"."models" SET state = \'available\' WHERE model = :m'), {"m": MODEL})
                models = await client.get("/v1/models", headers=headers)
                listed = models.status_code == 200 and any(m.get("id") == MODEL for m in models.json().get("data", []))
                await asyncio.sleep(1)
            check(listed, "the model appears in /v1/models")

            body = {"model": MODEL, "messages": [{"role": "user", "content": "fail"}]}
            reply = await client.post("/v1/chat/completions", headers=headers, json=body)
            error = reply.json().get("error", {})
            check(reply.status_code == 502, f"a job that fails on every attempt answers 502 (got {reply.status_code})")
            check(
                error.get("code") == "max_retries_exceeded"
                and error.get("type") == "server_error"
                and error.get("message") == "The job failed after all retries.",
                f"the code is max_retries_exceeded in the OpenAI format ({reply.text})",
            )
            with engine.connect() as conn:
                jobs = conn.execute(text('SELECT state, attempt FROM "pleiades"."jobs" WHERE email = :e'), {"e": EMAIL}).all()
            check(
                [(r.state, r.attempt) for r in jobs] == [("max_retries_exceeded", 4)] and worker.assigned == 4,
                f"one job, run once and retried three times, with no router retry ({jobs}, {worker.assigned} runs)",
            )

            async with client.stream("POST", "/v1/chat/completions", headers=headers, json={**body, "stream": True}) as stream:
                raw = (await stream.aread()).decode()
                status = stream.status_code
            frames = [json.loads(line[6:]) for line in raw.splitlines() if line.startswith("data: {")]
            codes = [f["error"].get("code") for f in frames if isinstance(f.get("error"), dict)]
            if status != 200:
                codes = [json.loads(raw).get("error", {}).get("code")]
            check(
                status in (200, 502) and codes == ["max_retries_exceeded"],
                f"streaming ends with max_retries_exceeded (status {status}, codes {codes})",
            )

            timeout = os.environ.get("E2E_JOB_TIMEOUT_SECONDS")
            if not timeout:
                print("skip job_timed_out: set E2E_JOB_TIMEOUT_SECONDS and start the gateway with PLEIADES_E2E_JOB_TIMEOUT_SECONDS")
                return
            started = time.monotonic()
            reply = await client.post("/v1/chat/completions", headers=headers, json={**body, "messages": [{"role": "user", "content": "hang"}]})
            elapsed = time.monotonic() - started
            check(reply.status_code == 504, f"a job with no answer answers 504 (got {reply.status_code})")
            check(
                reply.json().get("error", {}) == {
                    "message": "The job did not finish in time.",
                    "type": "server_error",
                    "code": "job_timed_out",
                },
                f"the code is job_timed_out with the fixed text ({reply.text})",
            )
            check(elapsed < float(timeout) + 30, f"the request ended near the job timeout ({elapsed:.1f} s)")
    finally:
        for task in tasks:
            task.cancel()
        clean(engine)
        engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
