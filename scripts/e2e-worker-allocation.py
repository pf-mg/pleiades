"""End-to-end check of the model allocation on the local stack, with a real local Ollama.

It registers a throwaway worker and stores an allocation for it in ``pleiades.worker_allocations``. The gateway sends
the allocation when the worker connects, the agent applies it and reports the models it announces:

1. allocation ``[model A]``: the worker announces only model A, although Ollama has more models installed;
2. allocation ``[model B, a model from a source that is not allowed]``: after a reconnection the worker announces
   only model B and the other model is refused (nothing is downloaded);
3. an empty allocation: the worker is not managed and announces every installed model again.

Nothing is pulled or deleted: only models that are already installed are allocated. The script never touches the
other workers or the production server.

Prerequisites: the local stack is up (``deploy/docker-compose.yml``) with the current gateway image, and Ollama
answers on ``127.0.0.1:11434`` with both models (defaults ``qwen2.5-coder:7b`` and ``gemma3:12b``). Run it with the
project environment:

    uv run --no-project python scripts/e2e-worker-allocation.py [model-a model-b]
"""
from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.parse import quote

import httpx
from sqlalchemy import create_engine, text

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from server.database import sqlalchemy_url  # noqa: E402
from server.governance.allocation import ACTIVE, Allocation, PostgresAllocationStore  # noqa: E402
from server.workers.registry import PostgresWorkerStore, WorkerRegistry  # noqa: E402

MODEL_A = sys.argv[1] if len(sys.argv) > 2 else "qwen2.5-coder:7b"
MODEL_B = sys.argv[2] if len(sys.argv) > 2 else "gemma3:12b"
FOREIGN = "hf.co/example-org/not-allowed-model"
WORKER_NAME = f"e2e-allocation-worker-{os.getpid()}"
OLLAMA_URL = "http://127.0.0.1:11434"


def check(condition: bool, label: str) -> None:
    print(("ok   " if condition else "FAIL ") + label)
    if not condition:
        raise SystemExit(1)


from e2e_common import wait_for_stack  # noqa: E402


def read_env() -> dict[str, str]:
    values = {}
    for line in (ROOT / "deploy" / ".env").read_text(encoding="utf-8").splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            key, _, value = line.partition("=")
            values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def cli(home: str, *args: str) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-m", "cli", *args],
        cwd=ROOT / "worker",
        env={**os.environ, "PLEIADES_WORKER_HOME": home, "OLLAMA_URL": OLLAMA_URL, "PLEIADES_WORKER_RUNTIME": "ollama"},
        capture_output=True,
        text=True,
        timeout=120,
    )


def announced(engine, worker_id: str) -> list[str]:
    with engine.connect() as conn:
        rows = conn.execute(text('SELECT model FROM "pleiades"."worker_models" WHERE worker_id = :w ORDER BY model'), {"w": worker_id})
        return [r.model for r in rows]


async def wait_for(predicate, seconds: float) -> bool:
    deadline = time.monotonic() + seconds
    while time.monotonic() < deadline:
        if predicate():
            return True
        await asyncio.sleep(1)
    return predicate()


def start_agent(home: str) -> subprocess.Popen:
    return subprocess.Popen(
        [sys.executable, "-m", "cli", "run"],
        cwd=ROOT / "worker",
        env={
            **os.environ,
            "PLEIADES_WORKER_HOME": home,
            "OLLAMA_URL": OLLAMA_URL,
            "PLEIADES_WORKER_RUNTIME": "ollama",
            "PLEIADES_MODEL_SOURCES": "ollama.com",
        },
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )


def stop_agent(proc: subprocess.Popen) -> str:
    proc.terminate()
    try:
        return proc.communicate(timeout=30)[0]
    except subprocess.TimeoutExpired:
        proc.kill()
        return proc.communicate()[0]


async def main() -> None:
    env = read_env()
    wait_for_stack()
    port = env.get("PLEIADES_POSTGRES_PORT", "4002")
    database_url = f"postgresql://pleiades:{quote(env['PLEIADES_POSTGRES_PASSWORD'])}@localhost:{port}/pleiades"
    worker_url = f"http://localhost:{env.get('PLEIADES_WORKER_PORT', '4001')}"

    installed = [m["name"] for m in httpx.get(f"{OLLAMA_URL}/api/tags", trust_env=False, timeout=10).json()["models"]]
    check(MODEL_A in installed and MODEL_B in installed, f"both models are already installed ({MODEL_A}, {MODEL_B})")

    engine = create_engine(sqlalchemy_url(database_url))
    with engine.begin() as conn:
        conn.execute(text('DELETE FROM "pleiades"."workers" WHERE name = :n'), {"n": WORKER_NAME})
    registry = WorkerRegistry(PostgresWorkerStore(database_url))
    allocations = PostgresAllocationStore(database_url)
    code = (await registry.create_code("e2e")).code
    home = tempfile.mkdtemp(prefix="pleiades-allocation-e2e-")
    proc: subprocess.Popen | None = None
    try:
        result = cli(home, "register", "--server", worker_url, "--code", code, "--name", WORKER_NAME)
        check(result.returncode == 0, f"register succeeds ({result.stderr.strip()})")
        worker_id = json.loads((Path(home) / "worker.json").read_text())["worker_id"]

        async def allocate(*models: str) -> None:
            await allocations.replace(worker_id, [Allocation(worker_id, m, "e2e", ACTIVE) for m in models])

        # 1. One model allocated: only it is announced.
        await allocate(MODEL_A)
        proc = start_agent(home)
        ok = await wait_for(lambda: announced(engine, worker_id) == [MODEL_A], 60)
        check(ok, f"allocation [A]: the worker announces only {MODEL_A} (got {announced(engine, worker_id)})")
        stop_agent(proc)

        # 2. Another model, plus one from a source that is not allowed.
        await allocate(MODEL_B, FOREIGN)
        proc = start_agent(home)
        ok = await wait_for(lambda: announced(engine, worker_id) == [MODEL_B], 60)
        check(ok, f"allocation [B, foreign]: the worker announces only {MODEL_B} (got {announced(engine, worker_id)})")
        await asyncio.sleep(2)
        check(f"{FOREIGN}" not in " ".join(m["name"] for m in httpx.get(f"{OLLAMA_URL}/api/tags", trust_env=False).json()["models"]), "the foreign model was not downloaded")
        stop_agent(proc)

        # 3. Empty allocation: not managed, everything installed is announced.
        await allocate()
        proc = start_agent(home)
        everything = lambda: MODEL_A in announced(engine, worker_id) and MODEL_B in announced(engine, worker_id)
        check(await wait_for(everything, 60), f"empty allocation: the worker announces all installed models again ({announced(engine, worker_id)})")
        output = stop_agent(proc)
        proc = None
        print("--- worker output (tail) ---")
        print(output[-1200:])
        after = [m["name"] for m in httpx.get(f"{OLLAMA_URL}/api/tags", trust_env=False).json()["models"]]
        check(sorted(after) == sorted(installed), "the installed models are unchanged")
    finally:
        if proc is not None:
            stop_agent(proc)
        with engine.begin() as conn:
            conn.execute(text('DELETE FROM "pleiades"."workers" WHERE name = :n'), {"n": WORKER_NAME})
        engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
