"""Rocket contract routes answered by the Pleiades layer: ``/health`` and ``/v1/app-version``.

Both routes are answered here, before the request reaches the gateway, because
the gateway has its own ``/health`` (authenticated) and registered routes cannot
be overridden after startup. Neither route needs authentication, reads the
database or touches a worker. The ``x-openwork-org-id`` header is accepted and
ignored, like any other header.

This module does not import the gateway, so it can be tested alone.
"""

from __future__ import annotations

import json
from typing import Any, Callable

# Version of the Pleiades release. Must match ``server/pyproject.toml`` and the
# default of ``PLEIADES_VERSION`` in ``deploy/docker-compose.yml`` (checked by a test).
VERSION = "1.0.0"
# Oldest Rocket Desktop release that works with this gateway.
MIN_SUPPORTED_DESKTOP = "0.0.0"

HEALTH_PATH = "/health"
APP_VERSION_PATH = "/v1/app-version"

HEALTH_BODY: dict[str, Any] = {"ok": True, "component": "pleiades-gateway", "version": VERSION}
APP_VERSION_BODY: dict[str, Any] = {
    "server": "pleiades",
    "version": VERSION,
    "minSupportedDesktop": MIN_SUPPORTED_DESKTOP,
}


class ContractRoutesMiddleware:
    """Pure ASGI middleware that answers ``GET`` (and ``HEAD``) on the two contract routes."""

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: dict, receive: Callable, send: Callable) -> None:
        if scope["type"] == "http" and scope.get("method", "GET") in ("GET", "HEAD"):
            path = scope.get("path", "")
            body_obj = HEALTH_BODY if path == HEALTH_PATH else APP_VERSION_BODY if path == APP_VERSION_PATH else None
            if body_obj is not None:
                body = json.dumps(body_obj).encode("utf-8")
                await send(
                    {
                        "type": "http.response.start",
                        "status": 200,
                        "headers": [
                            (b"content-type", b"application/json"),
                            (b"content-length", str(len(body)).encode("ascii")),
                            (b"cache-control", b"no-store"),
                        ],
                    }
                )
                await send({"type": "http.response.body", "body": b"" if scope["method"] == "HEAD" else body})
                return
        await self.app(scope, receive, send)
