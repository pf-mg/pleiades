"""End-to-end check of the model benchmark on the local stack, with a real local Ollama.

It registers a throwaway worker, then measures one small model twice:

1. ``python -m cli benchmark <model>`` (the CLI posts the result to the worker port);
2. the administrator route ``POST /pleiades/admin/workers/{id}/benchmarks`` (the server sends ``benchmark`` over the
   worker WebSocket, the agent measures it and answers with ``benchmark_result``).

Both must leave rows in ``pleiades.model_benchmarks``. The runs are short on purpose (a few prompts, few tokens),
so the GPU is busy for a short time only. The script never touches the other workers or the production server.

Prerequisites: the local stack is up (``deploy/docker-compose.yml``) with the current gateway image, and Ollama
answers on ``127.0.0.1:11434`` with the model (default ``qwen2.5-coder:7b``). Run it with the project environment:

    uv run --no-project python scripts/e2e-worker-benchmark.py [model]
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
from server.workers.registry import PostgresWorkerStore, WorkerRegistry  # noqa: E402

MODEL = sys.argv[1] if len(sys.argv) > 1 else "qwen2.5-coder:7b"
WORKER_NAME = f"e2e-benchmark-worker-{os.getpid()}"
OLLAMA_URL = "http://127.0.0.1:11434"
SHORT = {"PLEIADES_BENCHMARK_PROMPTS": "2", "PLEIADES_BENCHMARK_MAX_TOKENS": "24"}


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


def cli(home: str, *args: str, timeout: int = 600) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-m", "cli", *args],
        cwd=ROOT / "worker",
        env={**os.environ, "PLEIADES_WORKER_HOME": home, "OLLAMA_URL": OLLAMA_URL, "PLEIADES_WORKER_RUNTIME": "ollama"},
        capture_output=True,
        text=True,
        timeout=timeout,
    )


def rows(engine, worker_id: str) -> list:
    with engine.connect() as conn:
        return list(
            conn.execute(
                text(
                    'SELECT concurrency, tokens_per_second, ttft_p50_ms, ttft_p95_ms, peak_vram_gb, fits '
                    'FROM "pleiades"."model_benchmarks" WHERE worker_id = :w ORDER BY id'
                ),
                {"w": worker_id},
            )
        )


async def main() -> None:
    env = read_env()
    wait_for_stack()
    port = env.get("PLEIADES_POSTGRES_PORT", "4002")
    database_url = f"postgresql://pleiades:{quote(env['PLEIADES_POSTGRES_PASSWORD'])}@localhost:{port}/pleiades"
    worker_url = f"http://localhost:{env.get('PLEIADES_WORKER_PORT', '4001')}"
    admin_url = f"https://localhost:{env.get('PLEIADES_ADMIN_PORT', '4443')}"
    master_key = env["PLEIADES_MASTER_KEY"]

    engine = create_engine(sqlalchemy_url(database_url))
    with engine.begin() as conn:
        had_model = bool(conn.execute(text('SELECT 1 FROM "pleiades"."models" WHERE model = :m'), {"m": MODEL}).first())
        conn.execute(text('DELETE FROM "pleiades"."workers" WHERE name = :n'), {"n": WORKER_NAME})
    registry = WorkerRegistry(PostgresWorkerStore(database_url))
    code = (await registry.create_code("e2e")).code
    home = tempfile.mkdtemp(prefix="pleiades-benchmark-e2e-")
    proc: subprocess.Popen | None = None
    try:
        result = cli(home, "register", "--server", worker_url, "--code", code, "--name", WORKER_NAME)
        check(result.returncode == 0, f"register succeeds ({result.stderr.strip()})")
        worker_id = json.loads((Path(home) / "worker.json").read_text())["worker_id"]

        # 1. CLI path: short run, real model.
        started = time.monotonic()
        result = cli(home, "benchmark", MODEL, "--levels", "1,4,16", "--prompts", "2", "--max-tokens", "24")
        print(result.stdout, end="")
        check(result.returncode == 0, f"benchmark command succeeds ({result.stderr.strip()[-300:]})")
        print(f"     (took {time.monotonic() - started:.0f} s)")
        check("Result sent" in result.stdout, "the result is sent to the server")
        stored = rows(engine, worker_id)
        check([r.concurrency for r in stored] == [1, 4, 16], "one row per concurrency level is stored")
        check(all(r.fits and r.tokens_per_second > 0 and 0 < r.ttft_p50_ms <= r.ttft_p95_ms for r in stored), "tokens/s and TTFT are recorded")
        print("     rows:", [(r.concurrency, float(r.tokens_per_second), float(r.ttft_p50_ms), float(r.ttft_p95_ms), r.peak_vram_gb and float(r.peak_vram_gb)) for r in stored])
        check(not (Path(home) / "benchmark.lock").exists(), "the benchmark lock is released")
        leftovers = " ".join(p.read_text(encoding="utf-8", errors="replace") for p in Path(home).iterdir() if p.is_file())
        check("hash table" not in leftovers and "linked list" not in leftovers, "no prompt text in the state files")

        # 2. Panel path: the agent receives ``benchmark`` over the WebSocket.
        proc = subprocess.Popen(
            [sys.executable, "-m", "cli", "run"],
            cwd=ROOT / "worker",
            env={**os.environ, **SHORT, "PLEIADES_WORKER_HOME": home, "OLLAMA_URL": OLLAMA_URL, "PLEIADES_WORKER_RUNTIME": "ollama", "PLEIADES_WORKER_MODELS": MODEL},
            stdout=subprocess.PIPE,
            stderr=subprocess.STDOUT,
            text=True,
        )
        deadline = time.monotonic() + 40
        while time.monotonic() < deadline and "connected" not in cli(home, "status").stdout.replace("not connected", ""):
            await asyncio.sleep(1)
        check("connected" in cli(home, "status").stdout.replace("not connected", ""), "the agent connects")
        async with httpx.AsyncClient(verify=False, timeout=30) as client:
            reply = await client.post(
                f"{admin_url}/pleiades/admin/workers/{worker_id}/benchmarks",
                headers={"Authorization": f"Bearer {master_key}"},
                json={"model": MODEL},
            )
        check(reply.status_code == 202, f"the administrator request is accepted (got {reply.status_code} {reply.text[:120]})")
        deadline = time.monotonic() + 300
        while time.monotonic() < deadline and len(rows(engine, worker_id)) < 6:
            await asyncio.sleep(2)
        stored = rows(engine, worker_id)
        check(len(stored) == 6 and [r.concurrency for r in stored[3:]] == [1, 4, 16], "the agent stored its own three levels")
        print("     rows:", [(r.concurrency, float(r.tokens_per_second), float(r.ttft_p50_ms), float(r.ttft_p95_ms)) for r in stored[3:]])
    finally:
        if proc is not None:
            proc.terminate()
            print("--- worker output ---")
            print(proc.communicate(timeout=30)[0][-1500:])
        with engine.begin() as conn:
            conn.execute(
                text('DELETE FROM "pleiades"."model_benchmarks" WHERE worker_id IN (SELECT id FROM "pleiades"."workers" WHERE name = :n)'),
                {"n": WORKER_NAME},
            )
            conn.execute(text('DELETE FROM "pleiades"."workers" WHERE name = :n'), {"n": WORKER_NAME})
            if not had_model:
                conn.execute(text('DELETE FROM "pleiades"."models" WHERE model = :m'), {"m": MODEL})
        engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
