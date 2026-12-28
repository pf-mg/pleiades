"""End-to-end check of a personal worker on the local stack, with a fake worker.

A person asks the client port for a personal registration code, registers a worker with it and connects the
worker over WebSocket. The script checks, through the real gateway:

* the code is issued for the person the key names and makes a ``private`` worker with that owner;
* the owner sees ``minha-gpu/<model>`` in ``GET /v1/models``, and another person sees neither it nor the model
  (a private worker does not serve the cluster);
* the owner switches the worker to ``shared`` and back, and the model list of the other person follows;
* an allocation an administrator requested stays ``pending_owner``, is shown to the owner and becomes
  ``active`` when the owner accepts it;
* a worker without an owner cannot use the owner routes;
* ``unregister`` by the owner revokes the token.

Prerequisites: the local stack is up and the service key is in ``PLEIADES_E2E_SERVICE_KEY`` or in the file made
by ``scripts/e2e-stack.py up``. Run it with the project virtual environment:

    uv run --no-project python scripts/e2e-personal-worker.py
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
from server.governance.allocation import PENDING_OWNER, Allocation, PostgresAllocationStore  # noqa: E402
from server.workers.registry import PostgresWorkerStore, WorkerRegistry  # noqa: E402

SUFFIX = os.getpid()
MODEL = f"e2e-own-model-{SUFFIX}"
WORKER_NAME = f"e2e-personal-worker-{SUFFIX}"
FARM_NAME = f"e2e-farm-worker-{SUFFIX}"
OWNER = f"e2e-owner-{SUFFIX}"
OTHER = f"e2e-other-{SUFFIX}"


from e2e_common import wait_for_stack  # noqa: E402


def read_env() -> dict[str, str]:
    values = {}
    for line in (ROOT / "deploy" / ".env").read_text(encoding="utf-8").splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            key, _, value = line.partition("=")
            values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def check(condition: bool, label: str) -> None:
    print(("ok   " if condition else "FAIL ") + label)
    if not condition:
        raise SystemExit(1)


async def fake_worker(url: str, token: str, assigned: list[dict]) -> None:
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
    async with websockets.connect(url, additional_headers={"Authorization": f"Bearer {token}"}) as ws:
        await ws.send(json.dumps(hello))
        await ws.send(json.dumps({"type": "ready", "capacity": 2}))
        while True:
            try:
                message = json.loads(await asyncio.wait_for(ws.recv(), timeout=5))
            except asyncio.TimeoutError:
                await ws.send(json.dumps({"type": "heartbeat"}))
                continue
            if message.get("type") == "assign":
                assigned.append(message)
                job_id = message["job_id"]
                await ws.send(json.dumps({"type": "chunk", "job_id": job_id, "seq": 0, "delta": "hello"}))
                usage = {"prompt_tokens": 4, "completion_tokens": 1}
                await ws.send(json.dumps({"type": "done", "job_id": job_id, "finish_reason": "stop", "usage": usage}))


async def model_ids(client: httpx.AsyncClient, user: str, key: str) -> list[str]:
    reply = await client.get("/v1/models", headers={"Authorization": f"Bearer {key}", "x-openwebui-user-email": user})
    return [m["id"] for m in reply.json().get("data", [])] if reply.status_code == 200 else []


async def wait_models(client, user: str, key: str, expected: dict[str, bool], label: str) -> None:
    """Wait until each model id in ``expected`` is present (True) or absent (False) in the list of ``user``."""
    deadline = time.monotonic() + 40
    while time.monotonic() < deadline:
        ids = await model_ids(client, user, key)
        if all((model in ids) == present for model, present in expected.items()):
            check(True, label)
            return
        await asyncio.sleep(2)
    check(False, label)


async def main() -> None:
    env = read_env()
    wait_for_stack()
    key = e2e_service_key()
    port = env.get("PLEIADES_POSTGRES_PORT", "4002")
    database_url = f"postgresql://pleiades:{quote(env['PLEIADES_POSTGRES_PASSWORD'])}@localhost:{port}/pleiades"
    client_url = f"http://localhost:{env.get('PLEIADES_PORT', '4000')}"
    worker_url = f"http://localhost:{env.get('PLEIADES_WORKER_PORT', '4001')}"
    engine = create_engine(sqlalchemy_url(database_url))
    registry = WorkerRegistry(PostgresWorkerStore(database_url))
    allocations = PostgresAllocationStore(database_url)
    task: asyncio.Task | None = None
    assigned: list[dict] = []
    try:
        async with httpx.AsyncClient(base_url=client_url, timeout=30) as client, httpx.AsyncClient(
            base_url=worker_url, timeout=30
        ) as workers:
            owner_headers = {"Authorization": f"Bearer {key}", "x-openwebui-user-email": OWNER}
            check((await client.post("/v1/pleiades/workers/registration-code")).status_code == 401, "the code route needs a key")
            made = await client.post("/v1/pleiades/workers/registration-code", headers=owner_headers)
            check(made.status_code == 201 and made.json()["owner_email"] == OWNER, f"a personal code is issued for the key owner ({made.status_code})")
            reg = await workers.post("/pleiades/worker/register", json={"code": made.json()["code"], "name": WORKER_NAME})
            check(reg.status_code == 201 and (reg.json()["owner_email"], reg.json()["sharing"]) == (OWNER, "private"), "the worker starts private with the owner")
            token, worker_id = reg.json()["token"], reg.json()["worker_id"]
            worker_headers = {"Authorization": f"Bearer {token}"}

            task = asyncio.create_task(fake_worker(f"ws://localhost:{env.get('PLEIADES_WORKER_PORT', '4001')}/pleiades/worker/ws", token, assigned))
            deadline = time.monotonic() + 40
            approved = False
            while time.monotonic() < deadline and not approved:
                if task.done():
                    check(False, f"the fake worker stays connected ({task.exception()!r})")
                with engine.begin() as conn:
                    approved = bool(conn.execute(text('UPDATE "pleiades"."models" SET state = \'available\' WHERE model = :m'), {"m": MODEL}).rowcount)
                await asyncio.sleep(1)
            check(approved, "the worker announces its model")

            own = f"minha-gpu/{MODEL}"
            await wait_models(client, OWNER, key, {own: True, MODEL: False}, "the owner sees the own GPU model of a private worker")
            await wait_models(client, OTHER, key, {own: False, MODEL: False}, "another person sees neither it nor the private model")

            def chat(user: str, model: str):
                body = {"model": model, "messages": [{"role": "user", "content": "hi"}]}
                headers = {"Authorization": f"Bearer {key}", "x-openwebui-user-email": user}
                return client.post("/v1/chat/completions", headers=headers, json=body)

            mine = await chat(OWNER, own)
            check(mine.status_code == 200, f"the owner chats with the own GPU model ({mine.status_code} {mine.text[:200]})")
            check([a["model"] for a in assigned] == [MODEL], f"the worker receives the real model name ({[a['model'] for a in assigned]})")
            check(mine.json()["usage"].get("pleiades", {}).get("weighted_tokens") == 0, "the own GPU use weighs 0")
            with engine.connect() as conn:
                row = conn.execute(
                    text('SELECT weight, weighted_tokens, local, requested_model, model FROM "pleiades"."usage" WHERE email = :e'),
                    {"e": OWNER},
                ).one()
            check(
                (row.weight, row.weighted_tokens, row.local, row.requested_model, row.model) == (0, 0, True, own, MODEL),
                f"the use is stored as local with weight 0 ({tuple(row)})",
            )
            stranger = await chat(OTHER, own)
            check(
                stranger.status_code == 503 and "own_worker_unavailable" in stranger.text,
                f"another person cannot use it ({stranger.status_code} {stranger.text[:200]})",
            )
            check(len(assigned) == 1, "the request of the other person was not sent to the worker")

            changed = await workers.post("/pleiades/worker/sharing", headers=worker_headers, json={"sharing": "shared"})
            check(changed.status_code == 200, "the owner switches to shared")
            await wait_models(client, OTHER, key, {MODEL: True, own: False}, "a shared worker serves the cluster, still without the own GPU model")
            await workers.post("/pleiades/worker/sharing", headers=worker_headers, json={"sharing": "private"})
            await wait_models(client, OTHER, key, {MODEL: False}, "back to private, the model leaves the cluster")

            await allocations.replace(worker_id, [Allocation(worker_id, MODEL, "e2e-admin", PENDING_OWNER)])
            shown = await workers.get("/pleiades/worker/allocation", headers=worker_headers)
            check(shown.json()["pending"] == [{"model": MODEL, "requested_by": "e2e-admin"}] and shown.json()["active"] == [], "the allocation waits for the owner")
            accepted = await workers.post("/pleiades/worker/allocation/accept", headers=worker_headers)
            check(accepted.json()["accepted"] == [MODEL], "the owner accepts it")
            shown = await workers.get("/pleiades/worker/allocation", headers=worker_headers)
            check(shown.json()["active"] == [MODEL] and shown.json()["pending"] == [], "the allocation is active")

            task.cancel()
            task = None
            for _ in range(16):
                gone_reply = await chat(OWNER, own)
                if gone_reply.status_code == 503 and "own_worker_unavailable" in gone_reply.text:
                    break
                await asyncio.sleep(0.5)
            check(
                gone_reply.status_code == 503 and "own_worker_unavailable" in gone_reply.text,
                f"without its worker the request fails with own_worker_unavailable ({gone_reply.status_code} {gone_reply.text[:200]})",
            )
            check(len(assigned) == 1, "the request was not diverted to another worker")

            farm = await registry.register((await registry.create_code("e2e")).code, FARM_NAME)
            denied = await workers.post(
                "/pleiades/worker/sharing", headers={"Authorization": f"Bearer {farm.token}"}, json={"sharing": "private"}
            )
            check(denied.status_code == 403, "a worker without an owner cannot use the owner routes")

            gone = await workers.post("/pleiades/worker/unregister", headers=worker_headers)
            check(gone.status_code == 200, "the owner unregisters the worker")
            check((await workers.get("/pleiades/worker/allocation", headers=worker_headers)).status_code == 401, "the revoked token is refused")
    finally:
        if task is not None:
            task.cancel()
        with engine.begin() as conn:
            for name in (WORKER_NAME, FARM_NAME):
                conn.execute(text('DELETE FROM "pleiades"."workers" WHERE name = :n'), {"n": name})
            conn.execute(text('DELETE FROM "pleiades"."models" WHERE model = :m'), {"m": MODEL})
            conn.execute(text('DELETE FROM "pleiades"."jobs" WHERE email IN (:o, :x)'), {"o": OWNER, "x": OTHER})
            conn.execute(text('DELETE FROM "pleiades"."usage" WHERE email IN (:o, :x)'), {"o": OWNER, "x": OTHER})
            conn.execute(text('DELETE FROM "pleiades"."registration_codes" WHERE created_by IN (:o, \'e2e\')'), {"o": OWNER})
        engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
