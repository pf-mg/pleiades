"""End-to-end check that no prompt or response stays in the database.

A fake worker answers with a known text. Two requests (one streaming) carry a unique marker in the prompt.
Then the script scans every row of every table of the ``public`` (gateway) and ``pleiades`` schemas for the marker
of the prompt and the marker of the answer. The only place that may keep the prompt is ``pleiades.jobs.payload``, and
only until the TTL, so the script ages the jobs and runs the purge and then checks that the payload is gone too.
Run it with the project virtual environment, after ``scripts/e2e-stack.py up``:

    uv run --no-project python scripts/e2e-privacy.py
"""

from __future__ import annotations

import asyncio
import json
import secrets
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
from server.privacy.retention import PayloadPurger  # noqa: E402
from server.workers.registry import PostgresWorkerStore, WorkerRegistry  # noqa: E402

MODEL = "e2e-privacy-model"
WORKER_NAME = "e2e-privacy-worker"
EMAIL = "e2e-privacy-user"
PROMPT_MARKER = f"PROMPTMARK{secrets.token_hex(6)}"
ANSWER_MARKER = f"ANSWERMARK{secrets.token_hex(6)}"
ANSWER = [f"{ANSWER_MARKER} ", "part ", "two."]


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
                    if message["type"] == "assign":
                        asyncio.create_task(self._generate(ws, message["job_id"]))
            finally:
                beat.cancel()

    async def _heartbeat(self, ws) -> None:
        while True:
            await asyncio.sleep(5)
            await ws.send(json.dumps({"type": "heartbeat"}))

    async def _generate(self, ws, job_id: str) -> None:
        for seq, part in enumerate(ANSWER):
            await ws.send(json.dumps({"type": "chunk", "job_id": job_id, "seq": seq, "delta": part}))
            await asyncio.sleep(0.05)
        usage = {"prompt_tokens": 7, "completion_tokens": len(ANSWER)}
        await ws.send(json.dumps({"type": "done", "job_id": job_id, "finish_reason": "stop", "usage": usage}))


def check(condition: bool, label: str) -> None:
    print(("ok   " if condition else "FAIL ") + label)
    if not condition:
        raise SystemExit(1)


def find_marker(engine, marker: str) -> list[str]:
    """``schema.table`` of every table that has a row holding the marker."""
    found = []
    with engine.connect() as conn:
        tables = conn.execute(
            text(
                "SELECT table_schema, table_name FROM information_schema.tables "
                "WHERE table_schema IN ('public', 'pleiades') AND table_type = 'BASE TABLE'"
            )
        ).all()
        for schema, name in tables:
            query = f'SELECT EXISTS (SELECT 1 FROM "{schema}"."{name}" t WHERE t::text LIKE :m)'
            if conn.execute(text(query), {"m": f"%{marker}%"}).scalar_one():
                found.append(f"{schema}.{name}")
    return found


async def main() -> None:
    env = read_env()
    wait_for_stack()
    service_key = e2e_service_key()
    port = env.get("PLEIADES_POSTGRES_PORT", "4002")
    database_url = f"postgresql://pleiades:{quote(env['PLEIADES_POSTGRES_PASSWORD'])}@localhost:{port}/pleiades"
    engine = create_engine(sqlalchemy_url(database_url))
    with engine.begin() as conn:
        conn.execute(text('DELETE FROM "pleiades"."workers" WHERE name = :n'), {"n": WORKER_NAME})
    registry = WorkerRegistry(PostgresWorkerStore(database_url))
    registration = await registry.register((await registry.create_code("e2e")).code, WORKER_NAME)
    worker = FakeWorker(f"ws://localhost:{env.get('PLEIADES_WORKER_PORT', '4001')}/pleiades/worker/ws", registration.token)
    task = asyncio.create_task(worker.run())
    headers = {"Authorization": f"Bearer {service_key}", "x-openwebui-user-email": EMAIL}
    body = {"model": MODEL, "messages": [{"role": "user", "content": f"say hello {PROMPT_MARKER}"}]}
    purger = PayloadPurger(database_url, ttl_hours=1)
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
                listed = await client.get("/v1/models", headers=headers)
                if listed.status_code == 200 and any(m.get("id") == MODEL for m in listed.json().get("data", [])):
                    break
                await asyncio.sleep(2)

            reply = await client.post("/v1/chat/completions", headers=headers, json=body)
            check(reply.status_code == 200, f"non streaming answers 200 (got {reply.status_code})")
            check(ANSWER_MARKER in reply.json()["choices"][0]["message"]["content"], "the client receives the answer")
            streamed = ""
            async with client.stream("POST", "/v1/chat/completions", headers=headers, json={**body, "stream": True}) as stream:
                async for line in stream.aiter_lines():
                    if line.startswith("data: ") and line != "data: [DONE]":
                        for choice in json.loads(line[6:]).get("choices", []):
                            streamed += (choice.get("delta") or {}).get("content") or ""
            check(ANSWER_MARKER in streamed, "the client receives the streamed answer")

        deadline = time.monotonic() + 90
        spend_rows = 0
        while time.monotonic() < deadline:
            with engine.connect() as conn:
                spend_rows = conn.execute(text('SELECT count(*) FROM "LiteLLM_SpendLogs" WHERE model ILIKE :m'), {"m": f"%{MODEL}%"}).scalar_one()
            if spend_rows >= 2:
                break
            await asyncio.sleep(3)
        check(spend_rows >= 2, f"the gateway wrote its spend log rows, so the scan below is not empty ({spend_rows})")

        check(find_marker(engine, ANSWER_MARKER) == [], f"no table keeps the answer ({find_marker(engine, ANSWER_MARKER)})")
        holders = find_marker(engine, PROMPT_MARKER)
        check(holders == ["pleiades.jobs"], f"only the job payload keeps the prompt until the TTL ({holders})")
        with engine.connect() as conn:
            left = conn.execute(text('SELECT count(*) FROM "pleiades"."job_checkpoints"')).scalar_one()
        check(left == 0, "no checkpoint is kept after the jobs ended")

        with engine.begin() as conn:
            conn.execute(text('UPDATE "pleiades"."jobs" SET finished_at = now() - interval \'2 hours\' WHERE email = :e'), {"e": EMAIL})
        result = await purger.purge()
        check(result.payloads >= 2, f"the purge cleared the aged payloads ({result})")
        check(find_marker(engine, PROMPT_MARKER) == [], "after the TTL no table keeps the prompt")
    finally:
        task.cancel()
        with engine.begin() as conn:
            conn.execute(text('DELETE FROM "pleiades"."workers" WHERE name = :n'), {"n": WORKER_NAME})
            conn.execute(text('DELETE FROM "pleiades"."jobs" WHERE email = :e'), {"e": EMAIL})
            conn.execute(text('DELETE FROM "pleiades"."usage" WHERE email = :e'), {"e": EMAIL})
        purger.dispose()
        engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
