"""End-to-end check of the worker CLI (``python -m cli``) on the local stack, with a fake runtime.

A small HTTP server on 127.0.0.1 speaks the Ollama API (``/api/tags`` and ``/api/chat``). The script issues a
registration code in the local database, then drives the real CLI as a subprocess: ``register``, ``run``,
``status``, ``pause``, ``resume`` and ``unregister``. It sends ``POST /v1/chat/completions`` on the client
port, with and without streaming, compares the answers with what the fake runtime generated, closes a
streaming request halfway and checks that the runtime connection is dropped, and checks that the token is
revoked after ``unregister``.

Prerequisites: the local stack is up (``deploy/docker-compose.yml``), the gateway was started with
``PLEIADES_ROCKET_WEB_SERVICE_KEY`` and ``PLEIADES_ROCKET_WEB_ADDRESSES``, and the service key is in the
environment variable ``PLEIADES_E2E_SERVICE_KEY`` or in the file made by ``scripts/e2e-stack.py up``. Run it with the project virtual environment:

    uv run --no-project python scripts/e2e-worker-cli.py
"""
from __future__ import annotations

import asyncio
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import quote

import httpx
from sqlalchemy import create_engine, text

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from e2e_common import service_key as e2e_service_key  # noqa: E402
from server.database import sqlalchemy_url  # noqa: E402
from server.workers.registry import PostgresWorkerStore, WorkerRegistry  # noqa: E402

MODEL = f"e2e-cli-model-{os.getpid()}"
WORKER_NAME = f"e2e-cli-worker-{os.getpid()}"
ANSWER = ["The ", "CLI ", "worker ", "says ", "hello ", "to ", "Pleiades."]
EMAIL = "e2e-cli-user"
# The worker processes see a corporate proxy that refuses connections. The server and the runtime are on the\n# loopback, so the CLI must reach both without using it.\nDEAD_PROXY = {"HTTP_PROXY": "http://127.0.0.1:9", "HTTPS_PROXY": "http://127.0.0.1:9"}\n# The worker processes see a corporate proxy that refuses connections. The server and the runtime are on the
# loopback, so the CLI must reach both without using it.
DEAD_PROXY = {"HTTP_PROXY": "http://127.0.0.1:9", "HTTPS_PROXY": "http://127.0.0.1:9"}
seen_prompts: list[list[dict]] = []
dropped = threading.Event()
slow = threading.Event()


class FakeOllama(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.0"

    def log_message(self, *args) -> None:  # keep the output readable
        pass

    def _json(self, body: dict) -> None:
        raw = json.dumps(body).encode()
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def do_GET(self) -> None:  # noqa: N802
        if self.path == "/api/tags":
            self._json({"models": [{"name": MODEL}]})
        else:
            self.send_error(404)

    def do_POST(self) -> None:  # noqa: N802
        body = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))))
        if self.path != "/api/chat":
            self.send_error(404)
            return
        seen_prompts.append(body["messages"])
        self.send_response(200)
        self.send_header("Content-Type", "application/x-ndjson")
        self.end_headers()
        try:
            for part in ANSWER:
                self.wfile.write(json.dumps({"message": {"role": "assistant", "content": part}, "done": False}).encode() + b"\n")
                self.wfile.flush()
                time.sleep(1.0 if slow.is_set() else 0.05)
            final = {"message": {"role": "assistant", "content": ""}, "done": True, "done_reason": "stop", "prompt_eval_count": 11, "eval_count": len(ANSWER)}
            self.wfile.write(json.dumps(final).encode() + b"\n")
        except (BrokenPipeError, ConnectionResetError, OSError):
            dropped.set()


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


def cli(home: str, *args: str, env: dict | None = None) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, "-m", "cli", *args],
        cwd=ROOT / "worker",
        env={**os.environ, **DEAD_PROXY, "PLEIADES_WORKER_HOME": home, **(env or {})},
        capture_output=True,
        text=True,
        timeout=60,
    )


def start_worker(home: str, ollama_url: str) -> subprocess.Popen:
    return subprocess.Popen(
        [sys.executable, "-m", "cli", "run"],
        cwd=ROOT / "worker",
        env={**os.environ, **DEAD_PROXY, "PLEIADES_WORKER_HOME": home, "OLLAMA_URL": ollama_url, "PLEIADES_WORKER_RUNTIME": "ollama", "PLEIADES_MAX_CONCURRENCY": "2"},
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        text=True,
    )


async def main() -> None:
    env = read_env()
    wait_for_stack()
    service_key = e2e_service_key()
    port = env.get("PLEIADES_POSTGRES_PORT", "4002")
    database_url = f"postgresql://pleiades:{quote(env['PLEIADES_POSTGRES_PASSWORD'])}@localhost:{port}/pleiades"
    worker_url = f"http://localhost:{env.get('PLEIADES_WORKER_PORT', '4001')}"
    client_url = f"http://localhost:{env.get('PLEIADES_PORT', '4000')}"

    runtime = ThreadingHTTPServer(("127.0.0.1", 0), FakeOllama)
    runtime.handle_error = lambda *args: None  # the worker may reset idle connections
    threading.Thread(target=runtime.serve_forever, daemon=True).start()
    ollama_url = f"http://127.0.0.1:{runtime.server_address[1]}"

    engine = create_engine(sqlalchemy_url(database_url))
    with engine.begin() as conn:
        conn.execute(text('DELETE FROM "pleiades"."workers" WHERE name = :n'), {"n": WORKER_NAME})
    registry = WorkerRegistry(PostgresWorkerStore(database_url))
    code = (await registry.create_code("e2e")).code
    home = tempfile.mkdtemp(prefix="pleiades-cli-e2e-")
    proc: subprocess.Popen | None = None
    headers = {"Authorization": f"Bearer {service_key}", "x-openwebui-user-email": EMAIL}
    try:
        result = cli(home, "register", "--server", worker_url, "--code", code, "--name", WORKER_NAME)
        check(result.returncode == 0, f"register succeeds ({result.stderr.strip()})")
        token = (Path(home) / "worker.token").read_text().strip()
        check(token.startswith("pld_wk_") and token not in result.stdout, "token is in the file and not printed")
        check(cli(home, "register", "--server", worker_url, "--code", code).returncode == 1, "a second register is refused")

        # The model is announced by the first connection. Approve it, then reconnect to receive the policy.
        proc = start_worker(home, ollama_url)
        deadline = time.monotonic() + 40
        approved = False
        while time.monotonic() < deadline and not approved:
            with engine.begin() as conn:
                approved = bool(conn.execute(text('UPDATE "pleiades"."models" SET state = \'available\' WHERE model = :m'), {"m": MODEL}).rowcount)
            await asyncio.sleep(1)
        check(approved, "the worker announces its model")
        proc.terminate()
        proc.wait(timeout=20)
        proc = start_worker(home, ollama_url)

        async with httpx.AsyncClient(base_url=client_url, timeout=60) as client:
            deadline = time.monotonic() + 40
            while time.monotonic() < deadline:
                reply = await client.get("/v1/models", headers=headers)
                if reply.status_code == 200 and any(m.get("id") == MODEL for m in reply.json().get("data", [])):
                    break
                await asyncio.sleep(2)
            else:
                check(False, "the model appears in /v1/models")
            status = cli(home, "status")
            check("connected" in status.stdout and "not connected" not in status.stdout, "status shows the worker connected")

            body = {"model": MODEL, "messages": [{"role": "user", "content": "hello"}], "temperature": 0.1}
            reply = await client.post("/v1/chat/completions", headers=headers, json=body)
            check(reply.status_code == 200, f"non streaming answers 200 (got {reply.status_code})")
            check(reply.json()["choices"][0]["message"]["content"] == "".join(ANSWER), "non streaming content equals the runtime text")
            usage = reply.json()["usage"]
            check((usage["prompt_tokens"], usage["completion_tokens"]) == (11, len(ANSWER)), "usage is the runtime count")
            check(seen_prompts[-1][0]["content"] == "hello", "the prompt reaches the runtime")

            parts, done = [], False
            async with client.stream("POST", "/v1/chat/completions", headers=headers, json={**body, "stream": True}) as stream:
                check(stream.status_code == 200, "streaming answers 200")
                async for line in stream.aiter_lines():
                    if line == "data: [DONE]":
                        done = True
                    elif line.startswith("data: "):
                        for choice in json.loads(line[6:]).get("choices", []):
                            parts.append(choice.get("delta", {}).get("content") or "")
            check("".join(parts) == "".join(ANSWER) and done, "streamed content equals the runtime text and ends with [DONE]")

            slow.set()
            async with client.stream("POST", "/v1/chat/completions", headers=headers, json={**body, "stream": True}) as stream:
                async for line in stream.aiter_lines():
                    if line.startswith("data: ") and "CLI" in line:
                        break
            for _ in range(30):
                if dropped.is_set():
                    break
                await asyncio.sleep(0.5)
            slow.clear()
            check(dropped.is_set(), "closing the client drops the runtime connection")

            check(cli(home, "pause").returncode == 2, "pause without --for is refused")
            check(cli(home, "pause", "--for", "30m").returncode == 0, "pause --for 30m")
            await asyncio.sleep(3)
            check("Paused:" in cli(home, "status").stdout, "status shows the worker paused")
            check(cli(home, "resume").returncode == 0, "resume")
            await asyncio.sleep(3)
            reply = await client.post("/v1/chat/completions", headers=headers, json=body)
            check(reply.status_code == 200, "after resume jobs run again")

        proc.terminate()
        proc.wait(timeout=20)
        proc = None
        stored = " ".join(p.read_text(encoding="utf-8", errors="replace") for p in Path(home).iterdir() if p.is_file())
        check("hello" not in stored and "Pleiades." not in stored, "no prompt or answer text in the state files")
        result = cli(home, "unregister")
        check(result.returncode == 0 and not (Path(home) / "worker.token").exists(), "unregister removes the token")
        async with httpx.AsyncClient(timeout=10) as client:
            probe = await client.post(worker_url + "/pleiades/worker/unregister", headers={"Authorization": f"Bearer {token}"})
        check(probe.status_code == 401, "the revoked token is refused")
    finally:
        if proc is not None:
            proc.terminate()
            print('--- worker output ---')
            print(proc.communicate(timeout=20)[0][-2000:])
        runtime.shutdown()
        with engine.begin() as conn:
            conn.execute(text('DELETE FROM "pleiades"."workers" WHERE name = :n'), {"n": WORKER_NAME})
            conn.execute(text('DELETE FROM "pleiades"."jobs" WHERE email = :e'), {"e": EMAIL})
            conn.execute(text('DELETE FROM "pleiades"."usage" WHERE email = :e'), {"e": EMAIL})
            conn.execute(text('DELETE FROM "pleiades"."models" WHERE model = :m'), {"m": MODEL})
        engine.dispose()


if __name__ == "__main__":
    asyncio.run(main())
