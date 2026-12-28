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
    asyncio.run(main())
