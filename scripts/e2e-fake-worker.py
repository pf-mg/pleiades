"""End-to-end check of the Pleiades provider on the local stack, with a fake worker.

Registers a throwaway worker in the local database, connects it to the worker port over WebSocket and
answers every job with a known text through a fake runtime. Then it calls ``POST /v1/chat/completions`` on
the client port, with and without streaming, and compares what arrives with what the runtime generated.
It also closes a streaming request halfway and checks that the worker receives ``cancel``.

Requirements: the local stack is up (``deploy/docker-compose.yml``) and the gateway was started with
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


from e2e_common import wait_for_stack  # noqa: E402


def read_env() -> dict[str, str]:
    values = {}
    for line in (ROOT / "deploy" / ".env").read_text(encoding="utf-8").splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            key, _, value = line.partition("=")
            values[key.strip()] = value.strip().strip('"').strip("'")
    return values


class FakeWorker:
    def __init__(self, url: str, token: str) -> None:
        self.url, self.token = url, token
        self.assigned: list[dict] = []
        self.cancelled: list[str] = []
        self.slow = False

    async def run(self) -> None:
        hello = {
            "type": "hello",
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
            jobs: dict[str, asyncio.Task] = {}
            try:
                async for raw in ws:
                    message = json.loads(raw)
                    if message["type"] == "assign":
                        self.assigned.append(message)
                        jobs[message["job_id"]] = asyncio.create_task(self._generate(ws, message))
                    elif message["type"] == "cancel":
                        self.cancelled.append(message["job_id"])
                        task = jobs.pop(message["job_id"], None)
                        if task:
                            task.cancel()
            finally:
                beat.cancel()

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


def report_crash(task: asyncio.Task) -> None:
    if not task.cancelled() and task.exception() is not None:
        print(f"fake worker stopped: {task.exception()!r}")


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
    worker = FakeWorker(f"ws://localhost:{env.get('PLEIADES_WORKER_PORT', '4001')}/pleiades/worker/ws", registration.token)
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
    finally:
        task.cancel()
        with engine.begin() as conn:
            conn.execute(text('DELETE FROM "pleiades"."workers" WHERE name = \'e2e-fake-worker\''))
            conn.execute(text('DELETE FROM "pleiades"."jobs" WHERE email = :e'), {"e": EMAIL})
            conn.execute(text('DELETE FROM "pleiades"."usage" WHERE email = :e'), {"e": EMAIL})
        engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
