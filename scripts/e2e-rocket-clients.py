"""End-to-end check with both Rocket clients on the local stack (Requirements 18.2, 18.3 and 18.4).

The script starts a throwaway Rocket Web (own container, own Postgres, own network, one free local port), connects it
to the gateway of the compose project ``pleiades`` and to the development Keycloak, and tears everything down at the
end. It does not touch the containers of the regular Rocket Web (``rocket-web``, ``rocket-web-postgres``,
``rocket-web-keycloak``). A fake worker serves one model. The checks are:

* the model selector of Rocket Web lists ``auto`` first and Rocket Web defaults to ``auto``;
* a chat message sent in Rocket Web as a Keycloak user is answered and counted against the e-mail of that user;
* a personal key generated in Rocket Web, used the way Rocket Desktop does (``Authorization: Bearer sk-...``),
  lists ``auto`` first, is answered, and adds to the usage of the same e-mail;
* both credentials read the same quota for that e-mail, and bad credentials are refused.

Prerequisites: Docker, the image ``rocket-web`` built locally, the compose project running, ``scripts/e2e-stack.py up``
done (it gives the gateway the service key, the address and the URL of the throwaway Rocket Web). The passwords and the
Keycloak admin credentials are read from the ``.env`` of the ``rocket-web`` repository and never printed. If the
redirect of the local port is missing in the Keycloak client ``rocket-web``, it is added through the admin API and
removed at the end.

    uv run --no-project python scripts/e2e-stack.py up
    uv run --no-project python scripts/e2e-rocket-clients.py
    uv run --no-project python scripts/e2e-stack.py down

Settings (environment): ``ROCKET_WEB_REPO`` (default: ``rocket-web`` next to this repository), ``ROCKET_WEB_E2E_PORT``
(default 17190), ``PLEIADES_E2E_KEYCLOAK_URL`` (default: ``KEYCLOAK_PUBLIC_URL`` of the Rocket Web ``.env``) and
``ROCKET_WEB_E2E_USER`` (default ``usuario1``).
"""

from __future__ import annotations

import asyncio
import html
import json
import os
import re
import secrets
import subprocess
import sys
import tempfile
import time
from pathlib import Path
from urllib.parse import quote

import httpx
import websockets
from sqlalchemy import create_engine, text

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from e2e_common import (  # noqa: E402
    E2E_ENV_FILE,
    WEB_ADDRESS_VARIABLE,
    WEB_NAME,
    WEB_URL_VARIABLE,
    read_env_file,
    wait_for_stack,
)
from e2e_common import service_key as e2e_service_key  # noqa: E402
from server.database import sqlalchemy_url  # noqa: E402
from server.workers.registry import PostgresWorkerStore, WorkerRegistry  # noqa: E402

MODEL = "e2e-clients-model"
WORKER_NAME = "e2e-clients-worker"
POSTGRES_NAME = f"{WEB_NAME}-postgres"
NETWORK_NAME = WEB_NAME
PROMPT_TOKENS, COMPLETION_TOKENS = 2, 3
PER_REQUEST = PROMPT_TOKENS + COMPLETION_TOKENS
ROUTED_HEADER = "x-pleiades-routed-model"

PROTECTED = {"rocket-web", "rocket-web-postgres", "rocket-web-keycloak"}
KEYCLOAK_REALM = "rocket"
KEYCLOAK_CLIENT = "rocket-web"


def check(condition: bool, label: str) -> None:
    print(("ok   " if condition else "FAIL ") + label, flush=True)
    if not condition:
        raise SystemExit(1)


def docker(*args: str, check_result: bool = True, capture: bool = True) -> subprocess.CompletedProcess:
    # Only the throwaway containers are ever named in a mutating command.
    for name in args:
        if name in PROTECTED:
            raise SystemExit(f"refusing to run docker {args[0]} on {name}")
    return subprocess.run(["docker", *args], check=check_result, capture_output=capture, text=True)


class FakeWorker:
    def __init__(self, url: str, token: str) -> None:
        self.url, self.token = url, token

    async def run(self) -> None:
        hello = {
            "type": "hello",
            "version": "e2e",
            "runtimes": ["ollama"],
            "models": [{"name": MODEL, "runtime": "ollama", "loaded": True, "max_concurrency": 4}],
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
        usage = {"prompt_tokens": PROMPT_TOKENS, "completion_tokens": COMPLETION_TOKENS}
        await ws.send(json.dumps({"type": "done", "job_id": job["job_id"], "finish_reason": "stop", "usage": usage}))


class Keycloak:
    """Adds the redirect of the local port to the client ``rocket-web`` and removes it afterwards."""

    def __init__(self, base: str, user: str, password: str, redirect: str) -> None:
        self.base, self.user, self.password, self.redirect = base.rstrip("/"), user, password, redirect
        self.added = False

    async def _token(self, http: httpx.AsyncClient) -> dict[str, str]:
        reply = await http.post(
            f"{self.base}/realms/master/protocol/openid-connect/token",
            data={"grant_type": "password", "client_id": "admin-cli", "username": self.user, "password": self.password},
        )
        reply.raise_for_status()
        return {"Authorization": f"Bearer {reply.json()['access_token']}"}

    async def _client(self, http: httpx.AsyncClient, headers: dict[str, str]) -> dict:
        found = await http.get(
            f"{self.base}/admin/realms/{KEYCLOAK_REALM}/clients", params={"clientId": KEYCLOAK_CLIENT}, headers=headers
        )
        found.raise_for_status()
        return found.json()[0]

    async def ensure_redirect(self) -> None:
        async with httpx.AsyncClient(timeout=30) as http:
            headers = await self._token(http)
            client = await self._client(http, headers)
            if self.redirect in client.get("redirectUris", []):
                return
            client["redirectUris"] = [*client.get("redirectUris", []), self.redirect]
            put = await http.put(f"{self.base}/admin/realms/{KEYCLOAK_REALM}/clients/{client['id']}", json=client, headers=headers)
            put.raise_for_status()
            self.added = True

    async def remove_redirect(self) -> None:
        if not self.added:
            return
        async with httpx.AsyncClient(timeout=30) as http:
            headers = await self._token(http)
            client = await self._client(http, headers)
            client["redirectUris"] = [uri for uri in client.get("redirectUris", []) if uri != self.redirect]
            put = await http.put(f"{self.base}/admin/realms/{KEYCLOAK_REALM}/clients/{client['id']}", json=client, headers=headers)
            put.raise_for_status()
            self.added = False


def remove_web_containers() -> None:
    docker("rm", "-f", "-v", WEB_NAME, POSTGRES_NAME, check_result=False)
    docker("network", "rm", NETWORK_NAME, check_result=False)


def start_web(settings: dict[str, str], stack_env: dict[str, str], service_key: str, port: int, keycloak: str) -> None:
    """Start the throwaway Postgres and Rocket Web. Secrets go through a temporary env file, never the command line."""
    web_url = f"http://localhost:{port}"
    database_password = secrets.token_urlsafe(24).replace("-", "a").replace("_", "b")
    docker("network", "create", NETWORK_NAME)
    docker(
        "run", "-d", "--name", POSTGRES_NAME, "--network", NETWORK_NAME,
        "-e", "POSTGRES_USER=rocket", "-e", "POSTGRES_DB=rocket", "-e", f"POSTGRES_PASSWORD={database_password}",
        f"rocket-web-postgres:{settings.get('ROCKET_WEB_VERSION', '1.0.0')}",
    )
    for _ in range(60):
        if docker("exec", POSTGRES_NAME, "pg_isready", "-U", "rocket", "-d", "rocket", check_result=False).returncode == 0:
            break
        time.sleep(1)
    else:
        raise SystemExit("throwaway Postgres did not become ready")
    docker("exec", POSTGRES_NAME, "psql", "-U", "rocket", "-d", "rocket", "-c", "CREATE EXTENSION IF NOT EXISTS vector")
    environment = {
        "WEBUI_URL": web_url,
        "CORS_ALLOW_ORIGIN": web_url,
        "WEBUI_NAME": "Rocket",
        "WEBUI_SECRET_KEY": secrets.token_urlsafe(32),
        "ENABLE_PERSISTENT_CONFIG": "false",
        "ENABLE_SIGNUP": "false",
        "ENABLE_LOGIN_FORM": "false",
        "ENABLE_OAUTH_SIGNUP": "true",
        "ENABLE_API_KEY": "true",
        "DEFAULT_USER_ROLE": "pending",
        "DATABASE_URL": f"postgresql://rocket:{database_password}@{POSTGRES_NAME}:5432/rocket",
        "VECTOR_DB": "pgvector",
        "OAUTH_PROVIDER_NAME": "SSO",
        "OAUTH_CLIENT_ID": settings["OAUTH_CLIENT_ID"],
        "OAUTH_CLIENT_SECRET": settings["OAUTH_CLIENT_SECRET"],
        "OPENID_PROVIDER_URL": f"{keycloak}/realms/{KEYCLOAK_REALM}/.well-known/openid-configuration",
        "OPENID_REDIRECT_URI": f"{web_url}/oauth/oidc/callback",
        "OAUTH_SCOPES": "openid email profile",
        "OAUTH_CODE_CHALLENGE_METHOD": "S256",
        "OAUTH_ALLOWED_DOMAINS": settings.get("OAUTH_ALLOWED_DOMAINS", "*"),
        "ENABLE_OAUTH_ROLE_MANAGEMENT": settings.get("ENABLE_OAUTH_ROLE_MANAGEMENT", "false"),
        "OAUTH_ROLES_CLAIM": settings.get("OAUTH_ROLES_CLAIM", "roles"),
        "OAUTH_ALLOWED_ROLES": settings.get("OAUTH_ALLOWED_ROLES", "user,admin"),
        "OAUTH_ADMIN_ROLES": settings.get("OAUTH_ADMIN_ROLES", "admin"),
        # The variables of docs/rocket-web-setup.md.
        "OPENAI_API_BASE_URL": "http://pleiades-proxy:4000/v1",
        "OPENAI_API_KEY": service_key,
        "ENABLE_FORWARD_USER_INFO_HEADERS": "true",
        "DEFAULT_MODELS": "auto",
        # Without it, Open WebUI shows a regular user only the models an admin saved with access for that user.
        # Pleiades already decides which models a person may use, so Rocket Web lists what the gateway returns.
        "BYPASS_MODEL_ACCESS_CONTROL": "true",
        "ENABLE_OLLAMA_API": "false",
        "OFFLINE_MODE": "true",
        "RAG_EMBEDDING_MODEL_AUTO_UPDATE": "false",
        "RAG_RERANKING_MODEL_AUTO_UPDATE": "false",
        "WHISPER_MODEL_AUTO_UPDATE": "false",
        "SCARF_NO_ANALYTICS": "true",
        "DO_NOT_TRACK": "true",
        "ANONYMIZED_TELEMETRY": "false",
    }
    with tempfile.TemporaryDirectory() as folder:
        env_file = Path(folder) / "web.env"
        env_file.write_text("".join(f"{k}={v}\n" for k, v in environment.items()), encoding="utf-8")
        docker(
            "run", "-d", "--name", WEB_NAME, "--network", NETWORK_NAME, "--env-file", str(env_file),
            "-p", f"127.0.0.1:{port}:8080", settings.get("ROCKET_WEB_IMAGE", "rocket-web:1.0.0"),
        )
    # Second network: the gateway proxy sees this fixed address as the origin of the service key, and the gateway
    # reaches this container by name to validate personal keys.
    docker("network", "connect", "--ip", stack_env[WEB_ADDRESS_VARIABLE], "pleiades", WEB_NAME)


async def wait_for_web(http: httpx.AsyncClient, base: str) -> None:
    deadline = time.monotonic() + 240
    while time.monotonic() < deadline:
        try:
            if (await http.get(f"{base}/health")).status_code == 200:
                return
        except httpx.HTTPError:
            pass
        await asyncio.sleep(2)
    logs = docker("logs", "--tail", "30", WEB_NAME, check_result=False)
    print((logs.stdout + logs.stderr)[-2000:])
    raise SystemExit("throwaway Rocket Web did not become healthy")


async def sso_login(base: str, username: str, password: str) -> str:
    """Sign in through Keycloak like a browser (authorization code flow) and return the Rocket Web session token."""
    async with httpx.AsyncClient(timeout=60, follow_redirects=True) as http:
        page = await http.get(f"{base}/oauth/oidc/login")
        form = re.search(r'<form[^>]*action="([^"]+)"', page.text)
        if not form:
            raise SystemExit(f"no Keycloak login form (status {page.status_code}, url host {page.url.host})")
        await http.post(html.unescape(form.group(1)), data={"username": username, "password": password, "credentialId": ""})
        token = http.cookies.get("token")
    if not token:
        raise SystemExit("Rocket Web did not start a session after the Keycloak login")
    return token


async def main() -> None:
    web_repo = Path(os.environ.get("ROCKET_WEB_REPO") or ROOT.parent / "rocket-web")
    settings = read_env_file(web_repo / ".env")
    stack_env = read_env_file(E2E_ENV_FILE)
    for name in (WEB_URL_VARIABLE, WEB_ADDRESS_VARIABLE):
        if name not in stack_env:
            raise SystemExit("run scripts/e2e-stack.py up first")
    username = os.environ.get("ROCKET_WEB_E2E_USER", "usuario1")
    password = settings.get(f"ROCKET_PASSWORD_{username.upper()}", "")
    keycloak_url = (os.environ.get("PLEIADES_E2E_KEYCLOAK_URL") or settings.get("KEYCLOAK_PUBLIC_URL", "")).rstrip("/")
    if not password or not keycloak_url or not settings.get("KEYCLOAK_ADMIN_PASSWORD"):
        raise SystemExit("the .env of rocket-web needs the user password, KEYCLOAK_PUBLIC_URL and the Keycloak admin credentials")
    port = int(os.environ.get("ROCKET_WEB_E2E_PORT", "17190"))
    web = f"http://localhost:{port}"
    if port == int(settings.get("ROCKET_WEB_PORT", "17100")):
        raise SystemExit("the e2e port must differ from the port of the regular Rocket Web")

    env = read_env_file(ROOT / "deploy" / ".env")
    wait_for_stack()
    service_key = e2e_service_key()
    database_url = f"postgresql://pleiades:{quote(env['PLEIADES_POSTGRES_PASSWORD'])}@localhost:{env.get('PLEIADES_POSTGRES_PORT', '4002')}/pleiades"
    engine = create_engine(sqlalchemy_url(database_url))
    gateway = f"http://localhost:{env.get('PLEIADES_PORT', '4000')}"
    kc = Keycloak(keycloak_url, settings.get("KEYCLOAK_ADMIN_USER", "keycloak-admin"), settings["KEYCLOAK_ADMIN_PASSWORD"], f"{web}/oauth/oidc/callback")
    task: asyncio.Task | None = None

    def clean() -> None:
        with engine.begin() as conn:
            conn.execute(text('DELETE FROM "pleiades"."workers" WHERE name = :n'), {"n": WORKER_NAME})
            conn.execute(text('DELETE FROM "pleiades"."usage" WHERE model = :m'), {"m": MODEL})
            conn.execute(text('DELETE FROM "pleiades"."jobs" WHERE model = :m'), {"m": MODEL})
            conn.execute(text('DELETE FROM "pleiades"."auto_decisions" WHERE model = :m'), {"m": MODEL})
            conn.execute(text('DELETE FROM "pleiades"."model_profiles" WHERE model = :m'), {"m": MODEL})
            conn.execute(text('DELETE FROM "pleiades"."models" WHERE model = :m'), {"m": MODEL})

    def usage(email: str) -> list[tuple]:
        with engine.connect() as conn:
            rows = conn.execute(
                text(
                    'SELECT requested_model, model, input_tokens, output_tokens, weighted_tokens FROM "pleiades"."usage" '
                    "WHERE lower(email) = lower(:e) AND model = :m ORDER BY id"
                ),
                {"e": email, "m": MODEL},
            )
            return [(r[0], r[1], int(r[2]), int(r[3]), float(r[4])) for r in rows]

    clean()
    remove_web_containers()
    try:
        await kc.ensure_redirect()
        start_web(settings, stack_env, service_key, port, keycloak_url)
        async with httpx.AsyncClient(timeout=60) as http:
            await wait_for_web(http, web)

            registry = WorkerRegistry(PostgresWorkerStore(database_url))
            registration = await registry.register((await registry.create_code("e2e")).code, WORKER_NAME)
            worker = FakeWorker(f"ws://localhost:{env.get('PLEIADES_WORKER_PORT', '4001')}/pleiades/worker/ws", registration.token)
            task = asyncio.create_task(worker.run())
            task.add_done_callback(
                lambda t: print(f"fake worker stopped: {t.exception()!r}") if not t.cancelled() and t.exception() else None
            )
            deadline = time.monotonic() + 30
            while time.monotonic() < deadline:
                with engine.begin() as conn:
                    found = conn.execute(text('SELECT count(*) FROM "pleiades"."models" WHERE model = :m'), {"m": MODEL}).scalar_one()
                if found:
                    break
                await asyncio.sleep(1)
            with engine.begin() as conn:
                conn.execute(
                    text(
                        'INSERT INTO "pleiades"."model_profiles" (model, tier, capabilities, provisional, updated_by) '
                        "VALUES (:m, 1, '{}'::jsonb, false, 'e2e') ON CONFLICT (model) DO UPDATE SET tier = 1, provisional = false"
                    ),
                    {"m": MODEL},
                )
                conn.execute(text('UPDATE "pleiades"."models" SET state = \'available\' WHERE model = :m'), {"m": MODEL})

            def service_headers(email: str) -> dict[str, str]:
                return {"Authorization": f"Bearer {service_key}", "x-openwebui-user-email": email}

            # The service key as Rocket Web sends it, from the address of the throwaway container only.
            check(
                (await http.get(f"{gateway}/v1/models", headers={"Authorization": f"Bearer {service_key}"})).status_code == 403,
                "the service key without the e-mail header is refused",
            )

            session = await sso_login(web, username, password)
            web_headers = {"Authorization": f"Bearer {session}"}
            me = (await http.get(f"{web}/api/v1/auths/", headers=web_headers)).json()
            email = me["email"]
            check(me.get("role") in ("user", "admin"), f"{username} signed in through Keycloak (role {me.get('role')})")

            deadline = time.monotonic() + 90
            ids: list[str] = []
            while time.monotonic() < deadline:
                listed = await http.get(f"{web}/api/models", headers=web_headers)
                ids = [m.get("id") for m in listed.json().get("data", [])] if listed.status_code == 200 else []
                if MODEL in ids:
                    break
                await asyncio.sleep(2)
            if not ids:
                logs = docker("logs", "--tail", "25", WEB_NAME, check_result=False)
                print(f"/api/models answered {listed.status_code} {listed.text[:200]}\n{(logs.stdout + logs.stderr)[-1200:]}")
                probe = (
                    "import os,urllib.request as u,urllib.error as e\n"
                    "r=u.Request('http://pleiades-proxy:4000/v1/models',headers={'Authorization':'Bearer '+os.environ['OPENAI_API_KEY'],"
                    f"'X-OpenWebUI-User-Email':'{email}'}})\n"
                    "try:\n print(u.urlopen(r,timeout=10).status)\n"
                    "except e.HTTPError as x:\n print(x.code,x.read()[:200])\n"
                    "except Exception as x:\n print(repr(x))\n"
                )
                seen = docker("exec", WEB_NAME, "python", "-c", probe, check_result=False)
                print(f"probe from the Rocket Web container: {seen.stdout.strip()} {seen.stderr.strip()[-300:]}")
            check(ids[:1] == ["auto"] and MODEL in ids, f"the Rocket Web model selector lists auto first ({ids})")
            config = (await http.get(f"{web}/api/config", headers=web_headers)).json()
            check("auto" in str(config.get("default_models")), f"Rocket Web defaults to auto ({config.get('default_models')})")

            before = usage(email)
            check(before == [], "no usage yet for the test model")
            reply = await http.post(
                f"{web}/api/chat/completions",
                headers=web_headers,
                json={"model": "auto", "messages": [{"role": "user", "content": "what is the capital of france"}], "stream": False},
            )
            body = reply.json() if reply.status_code == 200 else {}
            check(reply.status_code == 200, f"a chat in Rocket Web is answered (got {reply.status_code} {reply.text[:200]})")
            check(MODEL in body["choices"][0]["message"]["content"], "the fake worker answered the Rocket Web chat")
            rows = usage(email)
            check(
                rows == [("auto", MODEL, PROMPT_TOKENS, COMPLETION_TOKENS, float(PER_REQUEST))],
                f"the Rocket Web chat is counted against {email} with Auto weight 1 ({rows})",
            )

            made = await http.post(f"{web}/api/v1/auths/api_key", headers=web_headers)
            personal = made.json().get("api_key") if made.status_code == 200 else None
            check(bool(personal) and personal.startswith("sk-"), f"a personal key is generated in Rocket Web (status {made.status_code})")
            desktop = {"Authorization": f"Bearer {personal}", "Accept": "application/json"}

            listed = await http.get(f"{gateway}/v1/models", headers=desktop)
            desktop_ids = [m.get("id") for m in listed.json().get("data", [])] if listed.status_code == 200 else []
            check(desktop_ids[:1] == ["auto"] and MODEL in desktop_ids, f"the personal key lists auto first ({desktop_ids})")

            reply = await http.post(
                f"{gateway}/v1/chat/completions",
                headers=desktop,
                json={"model": "auto", "messages": [{"role": "user", "content": "what is the capital of france"}]},
            )
            check(reply.status_code == 200, f"a call with the personal key is answered (got {reply.status_code} {reply.text[:200]})")
            check(reply.headers.get(ROUTED_HEADER) == MODEL, f"the personal key call is routed to the model ({reply.headers.get(ROUTED_HEADER)})")
            rows = usage(email)
            check(
                len(rows) == 2 and sum(r[4] for r in rows) == 2 * PER_REQUEST,
                f"the personal key adds to the same e-mail, {email} ({rows})",
            )

            by_personal = (await http.get(f"{gateway}/v1/pleiades/quota", headers=desktop)).json()
            by_service = (await http.get(f"{gateway}/v1/pleiades/quota", headers=service_headers(email))).json()
            check(
                by_personal["email"].lower() == email.lower() == by_service["email"].lower()
                and by_personal["windows"]["5h"]["used"] == by_service["windows"]["5h"]["used"] >= 2 * PER_REQUEST,
                f"both credentials read the same quota ({by_personal['windows']['5h']['used']})",
            )

            invalid = await http.get(f"{gateway}/v1/models", headers={"Authorization": "Bearer sk-not-a-real-key"})
            check(invalid.status_code == 401 and invalid.json().get("error") == "invalid_token", "an unknown personal key is refused")
    finally:
        if task is not None:
            task.cancel()
        try:
            clean()
        finally:
            engine.dispose()
            remove_web_containers()
            try:
                await kc.remove_redirect()
            except httpx.HTTPError as error:
                print(f"could not remove the Keycloak redirect {kc.redirect}: {error!r}")


if __name__ == "__main__":
    asyncio.run(main())
