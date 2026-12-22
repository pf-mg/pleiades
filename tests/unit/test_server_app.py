import asyncio
import socket

import httpx
import pytest

from server.app import (
    PortRoutingMiddleware,
    build_servers,
    install_pleiades,
    listener_of,
    route_class,
)
from server.config import ConfigError, GatewayConfig

PORTS = {8000: "client", 8001: "worker", 8002: "admin"}


@pytest.mark.parametrize(
    "method,path,expected",
    [
        ("POST", "/v1/chat/completions", "client"),
        ("POST", "/chat/completions", "client"),
        ("GET", "/v1/models", "client"),
        ("GET", "/models", "client"),
        ("GET", "/v1/app-version", "client"),
        ("GET", "/v1/pleiades/quota", "client"),
        ("POST", "/v1/pleiades/key-revocations", "client"),
        ("POST", "/v1/pleiades/workers/registration-code", "client"),
        ("OPTIONS", "/v1/chat/completions", "client"),
        ("GET", "/health", "health"),
        ("GET", "/pleiades/worker/ws", "worker"),
        ("POST", "/pleiades/worker/register", "worker"),
        # Not in the table: admin by default.
        ("GET", "/ui", "admin"),
        ("GET", "/key/generate", "admin"),
        ("POST", "/key/generate", "admin"),
        ("GET", "/metrics", "admin"),
        ("GET", "/pleiades/admin/ip-allowlist", "admin"),
        ("GET", "/pleiades/sso/login", "admin"),
        ("GET", "/v1/chat/completions", "admin"),
        ("POST", "/v1/models", "admin"),
        ("POST", "/health", "admin"),
        ("GET", "/v1/models/", "admin"),
        ("GET", "/V1/models", "admin"),
        ("GET", "/pleiades/worker", "admin"),
        ("GET", "/pleiades/worker/", "admin"),
        ("GET", "/pleiades/workers/x", "admin"),
    ],
)
def test_route_class(method, path, expected):
    assert route_class(path, method) == expected


def test_listener_of_uses_local_port_only():
    assert listener_of({"server": ("192.0.2.1", 8001), "headers": [(b"host", b"x:8000")]}, PORTS) == "worker"
    assert listener_of({"server": ("192.0.2.1", 9999)}, PORTS) is None
    assert listener_of({"server": None}, PORTS) is None
    assert listener_of({"server": ("/tmp/sock", None)}, PORTS) is None
    assert listener_of({}, PORTS) is None


async def _echo(scope, receive, send):
    if scope["type"] == "lifespan":
        while True:
            message = await receive()
            if message["type"] == "lifespan.startup":
                await send({"type": "lifespan.startup.complete"})
            else:
                await send({"type": "lifespan.shutdown.complete"})
                return
    if scope["type"] == "websocket":
        await receive()
        await send({"type": "websocket.accept"})
        await send({"type": "websocket.close", "code": 1000})
        return
    await receive()
    body = b"ok"
    await send({"type": "http.response.start", "status": 200, "headers": [(b"content-length", b"2")]})
    await send({"type": "http.response.body", "body": body})


async def _call(app, port, method, path):
    scope = {"type": "http", "method": method, "path": path, "server": ("127.0.0.1", port), "headers": []}
    sent = []

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message):
        sent.append(message)

    await app(scope, receive, send)
    return sent[0]["status"], b"".join(m.get("body", b"") for m in sent[1:])


def test_middleware_answers_404_outside_the_listener_class():
    app = PortRoutingMiddleware(_echo, PORTS)

    async def run():
        return {
            "client_ok": await _call(app, 8000, "GET", "/v1/models"),
            "client_admin": await _call(app, 8000, "GET", "/ui"),
            "client_worker": await _call(app, 8000, "POST", "/pleiades/worker/register"),
            "worker_client": await _call(app, 8001, "GET", "/v1/models"),
            "worker_ok": await _call(app, 8001, "POST", "/pleiades/worker/register"),
            "admin_ok": await _call(app, 8002, "GET", "/ui"),
            "admin_client": await _call(app, 8002, "POST", "/v1/chat/completions"),
            "health": [await _call(app, p, "GET", "/health") for p in (8000, 8001, 8002)],
            "unknown_port": await _call(app, 9999, "GET", "/v1/models"),
            "unknown_health": await _call(app, 9999, "GET", "/health"),
            "chat_404": await _call(app, 8002, "POST", "/chat/completions"),
        }

    r = asyncio.run(run())
    assert r["client_ok"][0] == 200
    assert r["client_admin"][0] == 404
    assert r["client_worker"][0] == 404
    assert r["worker_client"][0] == 404
    assert r["worker_ok"][0] == 200
    assert r["admin_ok"][0] == 200
    assert r["admin_client"][0] == 404
    assert [s for s, _ in r["health"]] == [200, 200, 200]
    assert r["unknown_port"][0] == 404
    assert r["unknown_health"][0] == 200
    assert b'"error": {"message"' in r["chat_404"][1]
    assert b'"error": "not_found"' in r["client_admin"][1]


def test_middleware_ignores_a_spoofed_host_header():
    app = PortRoutingMiddleware(_echo, PORTS)

    async def run():
        scope = {
            "type": "http", "method": "GET", "path": "/ui", "server": ("127.0.0.1", 8000),
            "headers": [(b"host", b"gateway:8002"), (b"x-forwarded-port", b"8002")],
        }
        sent = []

        async def receive():
            return {"type": "http.request", "body": b"", "more_body": False}

        async def send(message):
            sent.append(message)

        await app(scope, receive, send)
        return sent[0]["status"]

    assert asyncio.run(run()) == 404


def test_websocket_is_closed_outside_the_worker_listener():
    app = PortRoutingMiddleware(_echo, PORTS)

    async def run(port):
        sent = []

        async def receive():
            return {"type": "websocket.connect"}

        async def send(message):
            sent.append(message["type"])

        await app({"type": "websocket", "path": "/pleiades/worker/ws", "server": ("h", port), "headers": []}, receive, send)
        return sent

    assert asyncio.run(run(8000)) == ["websocket.close"]
    assert asyncio.run(run(8001)) == ["websocket.accept", "websocket.close"]


def _free_ports(n):
    socks = [socket.socket() for _ in range(n)]
    try:
        for s in socks:
            s.bind(("127.0.0.1", 0))
        return [s.getsockname()[1] for s in socks]
    finally:
        for s in socks:
            s.close()


def test_three_real_listeners_serve_only_their_class():
    from fastapi import FastAPI

    app = FastAPI()

    @app.get("/v1/models")
    def models():
        return {"ok": 1}

    @app.get("/ui")
    def ui():
        return {"ok": 1}

    @app.get("/health")
    def health():
        return {"ok": True}

    @app.get("/pleiades/worker/ping")
    def ping():
        return {"ok": 1}

    c, w, a = _free_ports(3)
    config = GatewayConfig(bind_host="127.0.0.1", client_port=c, worker_port=w, admin_port=a)
    install_pleiades(app, config)
    servers = build_servers(app, config)

    async def run():
        tasks = [asyncio.create_task(s.serve()) for s in servers.values()]
        try:
            for _ in range(100):
                if all(s.started for s in servers.values()):
                    break
                await asyncio.sleep(0.1)
            assert all(s.started for s in servers.values())
            async with httpx.AsyncClient() as http:
                async def status(port, path):
                    return (await http.get(f"http://127.0.0.1:{port}{path}")).status_code

                return {
                    "client": [await status(c, p) for p in ("/v1/models", "/ui", "/pleiades/worker/ping", "/health")],
                    "worker": [await status(w, p) for p in ("/v1/models", "/ui", "/pleiades/worker/ping", "/health")],
                    "admin": [await status(a, p) for p in ("/v1/models", "/ui", "/pleiades/worker/ping", "/health")],
                }
        finally:
            for s in servers.values():
                s.should_exit = True
            await asyncio.gather(*tasks)

    r = asyncio.run(run())
    assert r["client"] == [200, 404, 404, 200]
    assert r["worker"] == [404, 404, 200, 200]
    assert r["admin"] == [404, 200, 404, 200]


def test_lifespan_state_reaches_the_three_listeners_and_the_lifespan_runs_once():
    from contextlib import asynccontextmanager

    from fastapi import FastAPI, Request

    started = []

    @asynccontextmanager
    async def lifespan(_app):
        started.append(1)
        yield {"database": "db-handle"}

    app = FastAPI(lifespan=lifespan)

    @app.get("/v1/models")
    def client(request: Request):
        return {"database": request.state.database}

    @app.get("/pleiades/worker/ping")
    def worker(request: Request):
        return {"database": request.state.database}

    @app.get("/ui")
    def admin(request: Request):
        return {"database": request.state.database}

    c, w, a = _free_ports(3)
    config = GatewayConfig(bind_host="127.0.0.1", client_port=c, worker_port=w, admin_port=a)
    install_pleiades(app, config)
    servers = build_servers(app, config)

    async def run():
        tasks = [asyncio.create_task(s.serve()) for s in servers.values()]
        try:
            for _ in range(100):
                if all(s.started for s in servers.values()):
                    break
                await asyncio.sleep(0.1)
            async with httpx.AsyncClient() as http:
                return [
                    (await http.get(f"http://127.0.0.1:{port}{path}")).json()
                    for port, path in ((c, "/v1/models"), (w, "/pleiades/worker/ping"), (a, "/ui"))
                ]
        finally:
            for s in servers.values():
                s.should_exit = True
            await asyncio.gather(*tasks)

    assert asyncio.run(run()) == [{"database": "db-handle"}] * 3
    assert started == [1]


def test_forwarded_headers_are_trusted_only_from_the_proxy_address():
    config = GatewayConfig(trusted_proxy="198.51.100.2")
    servers = build_servers(_echo, config)
    for server in servers.values():
        assert server.config.proxy_headers is True
        assert server.config.forwarded_allow_ips == "198.51.100.2"


def test_config_defaults_and_env():
    config = GatewayConfig.from_env({})
    assert config.listeners == {
        "client": ("0.0.0.0", 8000),
        "worker": ("0.0.0.0", 8001),
        "admin": ("0.0.0.0", 8002),
    }
    custom = GatewayConfig.from_env(
        {"PLEIADES_GATEWAY_CLIENT_PORT": "9000", "PLEIADES_TRUSTED_PROXY": "192.0.2.9"}
    )
    assert custom.client_port == 9000 and custom.trusted_proxy == "192.0.2.9"


@pytest.mark.parametrize(
    "env",
    [
        {"PLEIADES_GATEWAY_CLIENT_PORT": "abc"},
        {"PLEIADES_GATEWAY_ADMIN_PORT": "70000"},
        {"PLEIADES_GATEWAY_WORKER_PORT": "8000"},
        {"PLEIADES_TRUSTED_PROXY": "*"},
    ],
)
def test_config_rejects_invalid_values(env):
    with pytest.raises(ConfigError):
        GatewayConfig.from_env(env)
