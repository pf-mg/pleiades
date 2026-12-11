"""Property 4: each listener serves only its own class of routes.

**Validates: Requirements 5.11, 5.12, 5.13, 7.2, 7.3**

The reference model below is written from the route table in the design, not
from ``server.app``. The middleware is driven with raw ASGI scopes, so the
listener comes only from the local port, as in production.

The credential half of the property (a worker token authenticates only on the
worker listener, personal and service keys never do) belongs to the
authentication tasks (6.x) and is covered there.
"""

from __future__ import annotations

import asyncio
from urllib.parse import quote

from hypothesis import given, settings, strategies as st

from server.app import PortRoutingMiddleware, route_class

PORTS = {8000: "client", 8001: "worker", 8002: "admin"}
UNKNOWN_PORT = 9999

CLIENT_TABLE = [
    ("POST", "/v1/chat/completions"),
    ("POST", "/chat/completions"),
    ("GET", "/v1/models"),
    ("GET", "/models"),
    ("GET", "/v1/app-version"),
    ("GET", "/v1/pleiades/quota"),
    ("POST", "/v1/pleiades/workers/registration-code"),
]
# Routes of the upstream gateway and of the Pleiades admin API: all admin.
UPSTREAM_PATHS = [
    "/ui",
    "/key/generate",
    "/key/list",
    "/user/new",
    "/team/new",
    "/model/new",
    "/model/info",
    "/spend/logs",
    "/metrics",
    "/login",
    "/sso/key/generate",
    "/config/yaml",
    "/pleiades/admin/ip-allowlist",
    "/pleiades/sso/login",
    "/pleiades/sso/callback",
    "/v1/embeddings",
    "/v1/completions",
    "/v1/responses",
    "/openapi.json",
    "/docs",
]
METHODS = ["GET", "POST", "PUT", "PATCH", "DELETE", "HEAD", "OPTIONS"]

segment = st.text(
    alphabet=st.characters(min_codepoint=33, max_codepoint=126, exclude_characters="?#"),
    min_size=1,
    max_size=8,
)


def _vary(path: str, draw) -> str:
    """Apply one of: none, trailing slash, double slash, upper case, percent-encoding, suffix."""
    kind = draw(st.sampled_from(["same", "slash", "double", "upper", "encoded", "suffix", "prefix"]))
    if kind == "slash":
        return path + "/"
    if kind == "double":
        return "/" + path
    if kind == "upper":
        return path.upper()
    if kind == "encoded":
        return quote(path, safe="")
    if kind == "suffix":
        return path + draw(segment)
    if kind == "prefix":
        return draw(segment) + path
    return path


@st.composite
def requests(draw):
    source = draw(st.sampled_from(["client", "upstream", "worker", "health", "random"]))
    if source == "client":
        method, path = draw(st.sampled_from(CLIENT_TABLE))
        method = draw(st.sampled_from([method, method, *METHODS]))
        path = _vary(path, draw)
    elif source == "upstream":
        method, path = draw(st.sampled_from(METHODS)), _vary(draw(st.sampled_from(UPSTREAM_PATHS)), draw)
    elif source == "worker":
        method = draw(st.sampled_from(METHODS))
        path = _vary("/pleiades/worker/" + draw(st.sampled_from(["ws", "register", "unregister", "x/y"])), draw)
    elif source == "health":
        method, path = draw(st.sampled_from(METHODS)), _vary("/health", draw)
    else:
        method = draw(st.sampled_from(METHODS))
        path = "/" + "/".join(draw(st.lists(segment, min_size=0, max_size=4)))
    return method, path


def reference_class(method: str, path: str) -> str:
    """The route table of the design, as an independent model."""
    if method in ("GET", "HEAD") and path == "/health":
        return "health"
    if path.startswith("/pleiades/worker/") and path != "/pleiades/worker/":
        return "worker"
    for m, p in CLIENT_TABLE:
        if path == p and (method == m or (method == "HEAD" and m == "GET")):
            return "client"
    if method == "OPTIONS" and path in {p for _, p in CLIENT_TABLE}:
        return "client"
    return "admin"


async def _reaches_handler(port: int, method: str, path: str) -> tuple[bool, int | None]:
    reached = []

    async def handler(scope, receive, send):
        reached.append(True)
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b""})

    app = PortRoutingMiddleware(handler, PORTS)
    scope = {"type": "http", "method": method, "path": path, "server": ("127.0.0.1", port), "headers": []}
    sent = []

    async def receive():
        return {"type": "http.request", "body": b"", "more_body": False}

    async def send(message):
        sent.append(message)

    await app(scope, receive, send)
    return bool(reached), sent[0]["status"]


@settings(max_examples=300, deadline=None)
@given(requests())
def test_each_listener_serves_only_its_class(request):
    method, path = request
    expected = reference_class(method, path)
    assert route_class(path, method) == expected

    async def run():
        return {port: await _reaches_handler(port, method, path) for port in (*PORTS, UNKNOWN_PORT)}

    results = asyncio.run(run())
    for port, (reached, status) in results.items():
        listener = PORTS.get(port)
        should_reach = expected == "health" or expected == listener
        assert reached == should_reach, (port, method, path)
        assert status == (200 if should_reach else 404), (port, method, path)


@settings(max_examples=100, deadline=None)
@given(requests(), st.sampled_from(sorted(PORTS)), st.sampled_from(sorted(PORTS)), st.text(max_size=12))
def test_headers_never_change_the_listener(request, port, claimed_port, host):
    method, path = request
    expected = reference_class(method, path)
    reached = []

    async def handler(scope, receive, send):
        reached.append(True)
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": b""})

    async def run():
        app = PortRoutingMiddleware(handler, PORTS)
        headers = [
            (b"host", f"{host}:{claimed_port}".encode("utf-8", "ignore")),
            (b"x-forwarded-port", str(claimed_port).encode()),
            (b"x-forwarded-host", f"gateway:{claimed_port}".encode()),
        ]
        scope = {"type": "http", "method": method, "path": path, "server": ("127.0.0.1", port), "headers": headers}

        async def receive():
            return {"type": "http.request", "body": b"", "more_body": False}

        async def send(message):
            pass

        await app(scope, receive, send)

    asyncio.run(run())
    assert bool(reached) == (expected in ("health", PORTS[port]))
