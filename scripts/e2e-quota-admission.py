"""End-to-end check of the quota admission on the local stack, with a fake worker.

A person over the 5 h limit is served with low priority while the worker is idle, and gets 429 with
``Retry-After`` and ``quota_exceeded`` while the only worker slot is busy. A person inside the limit is served
with normal priority. The service key comes from ``PLEIADES_E2E_SERVICE_KEY`` or from the file made by
``scripts/e2e-stack.py up``. Run it with the project virtual environment:

    uv run --no-project python scripts/e2e-quota-admission.py

With the gateway started with ``PLEIADES_OVER_QUOTA_MODE=wait`` and a short ``PLEIADES_LOW_PRIORITY_WAIT_SECONDS``,
set ``E2E_QUOTA_MODE=wait`` to check that the request waits and then ends with ``quota_wait_timeout``.
"""

from __future__ import annotations

import asyncio
import json
import os
import sys
import time
from datetime import datetime, timezone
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

MODEL = "e2e-quota-model"
OVER = "e2e-over-quota"
INSIDE = "e2e-inside-quota"
HOLDER = "e2e-holder"
WORKER_NAME = "e2e-quota-worker"


from e2e_common import wait_for_stack  # noqa: E402


def read_env() -> dict[str, str]:
    values = {}
    for line in (ROOT / "deploy" / ".env").read_text(encoding="utf-8").splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            key, _, value = line.partition("=")
            values[key.strip()] = value.strip().strip('"').strip("'")
    return values


class FakeWorker:
    """One slot. A job of ``HOLDER`` stays open until ``release`` is set."""

    def __init__(self, url: str, token: str) -> None:
        self.url, self.token = url, token
        self.release = asyncio.Event()
        self.holding = asyncio.Event()

    async def run(self) -> None:
        hello = {
            "type": "hello",
            "capabilities": ["model_push", "auto_update", "timed_pause"],
            "version": "e2e",
            "runtimes": ["ollama"],
            "models": [{"name": MODEL, "runtime": "ollama", "loaded": True, "max_concurrency": 1}],
            "security": {"runtimes": {"ollama": {"ok": True, "issues": []}}},
            "mode": "strict",
            "hardware": {"gpus": [{"name": "Fake GPU", "vram_total_gb": 8, "vram_free_gb": 8}]},
        }
        async with websockets.connect(self.url, additional_headers={"Authorization": f"Bearer {self.token}"}) as ws:
            await ws.send(json.dumps(hello))
            await ws.send(json.dumps({"type": "ready", "capacity": 1}))
            beat = asyncio.create_task(self._heartbeat(ws))
            try:
                async for raw in ws:
                    message = json.loads(raw)
                    if message["type"] == "assign":
                        asyncio.create_task(self._answer(ws, message))
            finally:
                beat.cancel()

    async def _heartbeat(self, ws) -> None:
        while True:
            await asyncio.sleep(5)
            await ws.send(json.dumps({"type": "heartbeat"}))

    async def _answer(self, ws, job: dict) -> None:
        text_ = job["messages"][-1]["content"]
        if text_ == "hold":
            self.holding.set()
            await self.release.wait()
        await ws.send(json.dumps({"type": "chunk", "job_id": job["job_id"], "seq": 0, "delta": "ok"}))
        usage = {"prompt_tokens": 1, "completion_tokens": 1}
        await ws.send(json.dumps({"type": "done", "job_id": job["job_id"], "finish_reason": "stop", "usage": usage}))


def check(condition: bool, label: str) -> None:
    print(("ok   " if condition else "FAIL ") + label)
    if not condition:
        raise SystemExit(1)


async def main() -> None:
    env = read_env()
    wait_for_stack()
    service_key = e2e_service_key()
    port = env.get("PLEIADES_POSTGRES_PORT", "4002")
    database_url = f"postgresql://pleiades:{quote(env['PLEIADES_POSTGRES_PASSWORD'])}@localhost:{port}/pleiades"
    engine = create_engine(sqlalchemy_url(database_url))

    def clean() -> None:
        with engine.begin() as conn:
            conn.execute(text('DELETE FROM "pleiades"."workers" WHERE name = :n'), {"n": WORKER_NAME})
            for email in (OVER, INSIDE, HOLDER):
                conn.execute(text('DELETE FROM "pleiades"."jobs" WHERE email = :e'), {"e": email})
                conn.execute(text('DELETE FROM "pleiades"."usage" WHERE email = :e'), {"e": email})
            conn.execute(text('DELETE FROM "pleiades"."quota_overrides" WHERE email = :e'), {"e": OVER})

    clean()
    registry = WorkerRegistry(PostgresWorkerStore(database_url))
    registration = await registry.register((await registry.create_code("e2e")).code, WORKER_NAME)
    worker = FakeWorker(f"ws://localhost:{env.get('PLEIADES_WORKER_PORT', '4001')}/pleiades/worker/ws", registration.token)
    task = asyncio.create_task(worker.run())
    task.add_done_callback(
        lambda t: print(f"fake worker stopped: {t.exception()!r}") if not t.cancelled() and t.exception() else None
    )
    task.add_done_callback(lambda t: print(f'fake worker stopped: {t.exception()!r}') if not t.cancelled() and t.exception() else None)

    def headers(email: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {service_key}", "x-openwebui-user-email": email}

    def body(content: str) -> dict:
        return {"model": MODEL, "messages": [{"role": "user", "content": content}]}

    def priorities(email: str) -> list[int]:
        with engine.connect() as conn:
            return [r[0] for r in conn.execute(text('SELECT priority FROM "pleiades"."jobs" WHERE email = :e'), {"e": email})]

    try:
        async with httpx.AsyncClient(base_url=f"http://localhost:{env.get('PLEIADES_PORT', '4000')}", timeout=60) as client:
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline:
                with engine.begin() as conn:
                    if conn.execute(text('UPDATE "pleiades"."models" SET state = \'available\' WHERE model = :m'), {"m": MODEL}).rowcount:
                        break
                await asyncio.sleep(1)
            deadline = time.monotonic() + 60
            while time.monotonic() < deadline:
                listed = await client.get("/v1/models", headers=headers(INSIDE))
                if listed.status_code == 200 and any(m.get("id") == MODEL for m in listed.json().get("data", [])):
                    break
                await asyncio.sleep(2)
            check(any(m.get("id") == MODEL for m in listed.json().get("data", [])), "the model appears in /v1/models")

            with engine.begin() as conn:
                conn.execute(
                    text('INSERT INTO "pleiades"."quota_overrides" (email, limit_5h, updated_by) VALUES (:e, 10, \'e2e\')'),
                    {"e": OVER},
                )
                conn.execute(
                    text(
                        'INSERT INTO "pleiades"."usage" (email, model, requested_model, input_tokens, output_tokens, weight, '
                        "weighted_tokens, local, at, client) VALUES (:e, :m, :m, 100, 0, 1, 100, false, :at, 'other')"
                    ),
                    {"e": OVER, "m": MODEL, "at": datetime.now(timezone.utc)},
                )

            reply = await client.post("/v1/chat/completions", headers=headers(INSIDE), json=body("hi"))
            check(reply.status_code == 200, f"a person inside the limit is served (got {reply.status_code})")
            check(priorities(INSIDE) == [0], f"inside the limit the job has normal priority ({priorities(INSIDE)})")

            reply = await client.post("/v1/chat/completions", headers=headers(OVER), json=body("hi"))
            check(reply.status_code == 200, f"over the limit with idle hardware is served (got {reply.status_code} {reply.text})")
            check(priorities(OVER) == [10], f"over the limit the job has low priority ({priorities(OVER)})")

            holder = asyncio.create_task(client.post("/v1/chat/completions", headers=headers(HOLDER), json=body("hold")))
            await asyncio.wait_for(worker.holding.wait(), 30)
            reply = await client.post("/v1/chat/completions", headers=headers(OVER), json=body("again"))
            check(reply.status_code == 429, f"over the limit without idle hardware answers 429 (got {reply.status_code})")
            retry_after = reply.headers.get("retry-after", "")
            check(retry_after.isdigit() and int(retry_after) >= 60, f"Retry-After is at least 60 s ({retry_after!r})")
            if os.environ.get("E2E_QUOTA_MODE") == "wait":
                check(
                    reply.json()["error"]["code"] == "quota_wait_timeout",
                    f"the wait ended with the code quota_wait_timeout ({reply.text})",
                )
            else:
                check(reply.json()["error"]["code"] == "quota_exceeded", f"the reason is quota_exceeded ({reply.text})")
            check(
                (await client.get("/v1/pleiades/quota", headers=headers(OVER))).json()["windows"]["5h"]["exceeded"],
                "GET /v1/pleiades/quota reports the exceeded window",
            )
            after = priorities(OVER)
            waiting = os.environ.get("E2E_QUOTA_MODE") == "wait"
            check(
                after == [10, 10] if waiting else after == [10],
                f"a rejected request creates no job, a waiting one creates exactly one low-priority job, with no router retry ({after})",
            )
            worker.release.set()
            check((await holder).status_code == 200, "the held request finishes")
    finally:
        task.cancel()
        clean()
        engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
