"""End-to-end check of the Auto model on the local stack, with a fake worker.

One throwaway worker serves three models of different tiers (1, 2 with vision, 4). The script checks that a simple
question goes to the smallest model, a hard one to the biggest, an image to the model with vision, that a session
keeps its model, that a missing tier is downgraded and logged, and that ``model`` and ``x-pleiades-routed-model``
name the model that answered, with and without streaming. It also checks the usage row (weight 1 for Auto).
The service key comes from ``PLEIADES_E2E_SERVICE_KEY`` or from the file made by ``scripts/e2e-stack.py up``:

    uv run --no-project python scripts/e2e-auto.py
"""

from __future__ import annotations

import asyncio
import json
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

SMALL, MIDDLE, BIG = "e2e-auto-small", "e2e-auto-vision", "e2e-auto-big"
TIERS = {SMALL: (1, {}), MIDDLE: (2, {"vision": True}), BIG: (4, {"vision": True, "tools": True})}
EMAIL = "e2e-auto-user"
WORKER_NAME = "e2e-auto-worker"
SIMPLE = "what is the capital of france"
HARD = "step by step, think through and compare and contrast the architecture of a distributed database"
IMAGE = [
    {"type": "text", "text": SIMPLE},
    {"type": "image_url", "image_url": {"url": "data:image/png;base64,AAAA"}},
]
HEADER = "x-pleiades-routed-model"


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
            "models": [{"name": name, "runtime": "ollama", "loaded": True, "max_concurrency": 4} for name in TIERS],
            "security": {"runtimes": {"ollama": {"ok": True, "issues": []}}},
            "mode": "strict",
            "hardware": {"gpus": [{"name": "Fake GPU", "vram_total_gb": 8, "vram_free_gb": 8}]},
        }
        async with websockets.connect(self.url, additional_headers={"Authorization": f"Bearer {self.token}"}) as ws:
            await ws.send(json.dumps(hello))
            await ws.send(json.dumps({"type": "ready", "capacity": 4}))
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
        await ws.send(json.dumps({"type": "chunk", "job_id": job["job_id"], "seq": 0, "delta": f"answered by {job['model']}"}))
        usage = {"prompt_tokens": 2, "completion_tokens": 3}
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
            for table in ("jobs", "usage", "auto_decisions"):
                conn.execute(text(f'DELETE FROM "pleiades"."{table}" WHERE email = :e'), {"e": EMAIL})
            for name in TIERS:
                conn.execute(text('DELETE FROM "pleiades"."model_profiles" WHERE model = :m'), {"m": name})
                conn.execute(text('DELETE FROM "pleiades"."models" WHERE model = :m'), {"m": name})

    def set_state(model: str, state: str) -> None:
        with engine.begin() as conn:
            conn.execute(text('UPDATE "pleiades"."models" SET state = :s WHERE model = :m'), {"s": state, "m": model})

    def decisions() -> list[tuple]:
        with engine.connect() as conn:
            rows = conn.execute(
                text('SELECT tier, model, downgraded FROM "pleiades"."auto_decisions" WHERE email = :e ORDER BY id'),
                {"e": EMAIL},
            )
            return [tuple(r) for r in rows]

    clean()
    registry = WorkerRegistry(PostgresWorkerStore(database_url))
    registration = await registry.register((await registry.create_code("e2e")).code, WORKER_NAME)
    worker = FakeWorker(f"ws://localhost:{env.get('PLEIADES_WORKER_PORT', '4001')}/pleiades/worker/ws", registration.token)
    task = asyncio.create_task(worker.run())
    task.add_done_callback(
        lambda t: print(f"fake worker stopped: {t.exception()!r}") if not t.cancelled() and t.exception() else None
    )

    def headers(session: str | None = None) -> dict[str, str]:
        found = {"Authorization": f"Bearer {service_key}", "x-openwebui-user-email": EMAIL}
        return {**found, "x-pleiades-session-id": session} if session else found

    def body(content, stream: bool = False, **extra) -> dict:
        return {"model": "auto", "messages": [{"role": "user", "content": content}], "stream": stream, **extra}

    try:
        async with httpx.AsyncClient(base_url=f"http://localhost:{env.get('PLEIADES_PORT', '4000')}", timeout=60) as client:
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline:
                with engine.begin() as conn:
                    found = [
                        conn.execute(text('SELECT count(*) FROM "pleiades"."models" WHERE model = :m'), {"m": m}).scalar_one()
                        for m in TIERS
                    ]
                if all(found):
                    break
                await asyncio.sleep(1)
            with engine.begin() as conn:
                for name, (tier, capabilities) in TIERS.items():
                    conn.execute(
                        text(
                            'INSERT INTO "pleiades"."model_profiles" (model, tier, capabilities, provisional, updated_by) '
                            "VALUES (:m, :t, CAST(:c AS jsonb), false, 'e2e') ON CONFLICT (model) DO UPDATE SET "
                            "tier = :t, capabilities = CAST(:c AS jsonb), provisional = false"
                        ),
                        {"m": name, "t": tier, "c": json.dumps(capabilities)},
                    )
            for name in TIERS:
                set_state(name, "available")
            deadline = time.monotonic() + 60
            while time.monotonic() < deadline:
                listed = await client.get("/v1/models", headers=headers())
                ids = [m.get("id") for m in listed.json().get("data", [])] if listed.status_code == 200 else []
                if all(name in ids for name in TIERS):
                    break
                await asyncio.sleep(2)
            check(ids[:1] == ["auto"] and all(name in ids for name in TIERS), f"auto is first in /v1/models ({ids})")

            async def ask(content, session=None, stream=False, **extra):
                if not stream:
                    reply = await client.post("/v1/chat/completions", headers=headers(session), json=body(content, **extra))
                    return reply, (reply.json() if reply.status_code == 200 else {})
                async with client.stream("POST", "/v1/chat/completions", headers=headers(session), json=body(content, True, **extra)) as reply:
                    raw = (await reply.aread()).decode()
                events = [json.loads(line[6:]) for line in raw.splitlines() if line.startswith("data: ") and line != "data: [DONE]"]
                return reply, {"model": next((e["model"] for e in events if e.get("model")), None), "events": events}

            reply, data = await ask(SIMPLE)
            check(reply.status_code == 200, f"a simple question is answered (got {reply.status_code} {reply.text[:200]})")
            check(data["model"] == SMALL and reply.headers.get(HEADER) == SMALL, f"simple -> smallest model (model={data['model']}, header={reply.headers.get(HEADER)})")
            check(SMALL in data["choices"][0]["message"]["content"], "the worker of the chosen model answered")

            reply, data = await ask(HARD)
            check(data["model"] == BIG and reply.headers.get(HEADER) == BIG, f"hard -> biggest model ({data.get('model')})")

            reply, data = await ask(IMAGE)
            check(data["model"] == MIDDLE, f"an image goes to the smallest model with vision ({data.get('model')})")

            reply, data = await ask(SIMPLE, tools=[{"type": "function", "function": {"name": "f", "parameters": {"type": "object"}}}])
            check(data["model"] == BIG, f"tools go to the only model with tools ({data.get('model')})")

            reply, data = await ask(HARD, session="s1")
            reply2, data2 = await ask(SIMPLE, session="s1")
            check(data["model"] == data2["model"] == BIG and reply2.headers.get(HEADER) == BIG, "a session keeps its model")
            _, other = await ask(SIMPLE, session="s2")
            check(other["model"] == SMALL, "another session is chosen again")

            reply, data = await ask(HARD, stream=True)
            check(
                reply.status_code == 200 and data["model"] == BIG and reply.headers.get(HEADER) == BIG,
                f"streaming names the routed model (model={data.get('model')}, header={reply.headers.get(HEADER)})",
            )

            set_state(BIG, "unavailable")
            before = len(decisions())
            reply, data = await ask(HARD)
            check(data.get("model") == MIDDLE, f"without the tier, the nearest tier below answers ({data.get('model')})")
            check(decisions()[before:] == [(4, MIDDLE, True)], f"the downgrade is logged ({decisions()[before:]})")
            set_state(BIG, "available")

            logged = decisions()
            check((1, SMALL, False) in logged and (4, BIG, False) in logged, f"decisions are logged ({logged})")
            with engine.connect() as conn:
                rows = conn.execute(
                    text('SELECT requested_model, weight FROM "pleiades"."usage" WHERE email = :e'), {"e": EMAIL}
                ).all()
            check(bool(rows) and all(r[0] == "auto" and float(r[1]) == 1.0 for r in rows), f"Auto weighs 1 in the usage ({rows[:2]})")
    finally:
        task.cancel()
        clean()
        engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
