"""End-to-end check of job interruption and resume on the local stack, with a fake worker.

One worker with one slot serves a streaming request of a person over the quota (low priority). While it runs, a
request of a person inside the quota arrives. The gateway interrupts the first job (``preempt``), the worker answers
``preempted``, the inside-quota job runs, and the first job is assigned again with ``resume``. The check compares the
streamed text of the interrupted request with the text of an uninterrupted run, looks for the SSE keep-alive comments
sent while the job was interrupted, and counts the jobs created. Run it with the project virtual environment:

    uv run --no-project python scripts/e2e-preemption.py

The service key comes from ``PLEIADES_E2E_SERVICE_KEY`` or from the file made by ``scripts/e2e-stack.py up``.
"""

from __future__ import annotations

import asyncio
import json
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

MODEL = "e2e-preempt-model"
OVER = "e2e-preempt-over"
INSIDE = "e2e-preempt-inside"
WORKER_NAME = "e2e-preempt-worker"
WORDS = [f"word{i} " for i in range(12)]
STEP_SECONDS = 0.4
INSIDE_HOLD_SECONDS = 17.0


from e2e_common import wait_for_stack  # noqa: E402


def read_env() -> dict[str, str]:
    values = {}
    for line in (ROOT / "deploy" / ".env").read_text(encoding="utf-8").splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            key, _, value = line.partition("=")
            values[key.strip()] = value.strip().strip('"').strip("'")
    return values


class FakeWorker:
    """One slot. It writes ``WORDS`` one per chunk and continues after the words of a ``resume``."""

    def __init__(self, url: str, token: str) -> None:
        self.url, self.token = url, token
        self.assigned: list[dict] = []
        self.preempts: list[str] = []
        self.cancelled: list[str] = []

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
            jobs: dict[str, asyncio.Task] = {}
            last_seq: dict[str, int] = {}
            try:
                async for raw in ws:
                    message = json.loads(raw)
                    kind, job_id = message["type"], message.get("job_id")
                    if kind == "assign":
                        self.assigned.append(message)
                        resume = message.get("resume") or {}
                        last_seq[job_id] = resume.get("next_seq", 0) - 1
                        jobs[job_id] = asyncio.create_task(self._generate(ws, message, last_seq))
                    elif kind == "preempt":
                        self.preempts.append(job_id)
                        task = jobs.pop(job_id, None)
                        if task:
                            task.cancel()
                            await asyncio.gather(task, return_exceptions=True)
                            await ws.send(json.dumps({"type": "preempted", "job_id": job_id, "seq": last_seq[job_id]}))
                    elif kind == "cancel":
                        self.cancelled.append(job_id)
                        task = jobs.pop(job_id, None)
                        if task:
                            task.cancel()
            finally:
                beat.cancel()

    async def _heartbeat(self, ws) -> None:
        while True:
            await asyncio.sleep(5)
            await ws.send(json.dumps({"type": "heartbeat"}))

    async def _generate(self, ws, job: dict, last_seq: dict[str, int]) -> None:
        job_id = job["job_id"]
        if job["messages"][-1]["content"] == "hold":
            await asyncio.sleep(INSIDE_HOLD_SECONDS)
        resume = job.get("resume") or {}
        seq = resume.get("next_seq", 0)
        for word in WORDS[resume.get("chunks", 0) :]:
            await ws.send(json.dumps({"type": "chunk", "job_id": job_id, "seq": seq, "delta": word}))
            last_seq[job_id] = seq
            seq += 1
            await asyncio.sleep(STEP_SECONDS)
        usage = {"prompt_tokens": 5, "completion_tokens": len(WORDS) - resume.get("chunks", 0)}
        await ws.send(json.dumps({"type": "done", "job_id": job_id, "finish_reason": "stop", "usage": usage}))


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
            for email in (OVER, INSIDE):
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

    def headers(email: str) -> dict[str, str]:
        return {"Authorization": f"Bearer {service_key}", "x-openwebui-user-email": email}

    def body(content: str, stream: bool) -> dict:
        return {"model": MODEL, "stream": stream, "messages": [{"role": "user", "content": content}]}

    try:
        async with httpx.AsyncClient(base_url=f"http://localhost:{env.get('PLEIADES_PORT', '4000')}", timeout=120) as client:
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

            streamed: list[str] = []
            comments: list[str] = []
            usage_seen: dict = {}
            finish = None

            async def over_stream() -> int:
                nonlocal finish
                async with client.stream("POST", "/v1/chat/completions", headers=headers(OVER), json={**body("go", True), "stream_options": {"include_usage": True}}) as stream:
                    async for line in stream.aiter_lines():
                        if line.startswith(":"):
                            comments.append(line)
                        elif line.startswith("data: ") and line != "data: [DONE]":
                            chunk = json.loads(line[6:])
                            for choice in chunk.get("choices", []):
                                streamed.append((choice.get("delta") or {}).get("content") or "")
                                finish = choice.get("finish_reason") or finish
                            usage_seen.update(chunk.get("usage") or {})
                    return stream.status_code

            over = asyncio.create_task(over_stream())
            deadline = time.monotonic() + 30
            while len([p for p in streamed if p]) < 3 and time.monotonic() < deadline:
                await asyncio.sleep(0.1)
            check(len([p for p in streamed if p]) >= 3, "the over-quota stream started")
            inside = await client.post("/v1/chat/completions", headers=headers(INSIDE), json=body("hold", False))
            check(inside.status_code == 200, f"the inside-quota request is served (got {inside.status_code} {inside.text[:200]})")
            check(inside.json()["choices"][0]["message"]["content"] == "".join(WORDS), "the inside-quota answer is complete")
            check(await over == 200, "the interrupted stream ends with 200")

            check(len(worker.preempts) == 1, f"the worker received one preempt ({worker.preempts})")
            check(len(worker.assigned) == 3, f"the worker received three assigns ({len(worker.assigned)})")
            resumed = worker.assigned[2]
            check("resume" not in worker.assigned[0] and "resume" not in worker.assigned[1], "the first assigns have no resume")
            check(resumed["job_id"] == worker.assigned[0]["job_id"], "the interrupted job is the one that resumed")
            check(resumed["resume"]["text"] != "" and "".join(WORDS).startswith(resumed["resume"]["text"]), "resume carries the text generated so far")
            check("".join(streamed) == "".join(WORDS), f"the streamed text has nothing lost or repeated ({''.join(streamed)!r})")
            check(finish == "stop", "the stream ends with finish_reason stop")
            check(usage_seen.get("completion_tokens") == len(WORDS), f"usage counts the whole answer ({usage_seen})")
            check(len(comments) >= 1, f"SSE comments were sent while the job was interrupted ({comments[:3]})")
            with engine.connect() as conn:
                rows = conn.execute(text('SELECT priority, state, attempt FROM "pleiades"."jobs" WHERE email = :e'), {"e": OVER}).all()
                left = conn.execute(text('SELECT count(*) FROM "pleiades"."job_checkpoints"')).scalar_one()
            check([(r.priority, r.state, r.attempt) for r in rows] == [(10, "done", 0)], f"one low-priority job, done, no failure counted ({rows})")
            check(left == 0, "no checkpoint is kept after the job ended")
    finally:
        task.cancel()
        clean()
        engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
