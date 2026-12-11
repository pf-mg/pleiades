"""Rocket contract routes: /health and /v1/app-version (Requirements 6.2, 6.3, 6.8)."""

import re
import tomllib
from pathlib import Path

import httpx
import pytest
from starlette.applications import Starlette
from starlette.responses import PlainTextResponse
from starlette.routing import Route

from server.app import PortRoutingMiddleware
from server.contract import MIN_SUPPORTED_DESKTOP, VERSION, ContractRoutesMiddleware

ROOT = Path(__file__).resolve().parents[2]
PORTS = {8000: "client", 8001: "worker", 8002: "admin"}


def _gateway_stub():
    async def unauthorized(request):
        return PlainTextResponse("gateway", status_code=401)

    app = Starlette(routes=[Route("/health", unauthorized), Route("/v1/app-version", unauthorized)])
    app.add_middleware(ContractRoutesMiddleware)
    app.add_middleware(PortRoutingMiddleware, port_to_listener=PORTS)
    return app


def _client(port: int) -> httpx.AsyncClient:
    # httpx puts the URL port in scope["server"], which the middleware reads.
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=_gateway_stub()), base_url=f"http://testserver:{port}")


@pytest.mark.asyncio
@pytest.mark.parametrize("port", [8000, 8001, 8002])
async def test_health_on_every_port_without_auth(port):
    async with _client(port) as client:
        response = await client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"ok": True, "component": "pleiades-gateway", "version": VERSION}


@pytest.mark.asyncio
async def test_app_version_on_client_port_ignores_org_header():
    async with _client(8000) as client:
        plain = await client.get("/v1/app-version")
        with_org = await client.get("/v1/app-version", headers={"x-openwork-org-id": "any", "authorization": "Bearer x"})
    expected = {"server": "pleiades", "version": VERSION, "minSupportedDesktop": MIN_SUPPORTED_DESKTOP}
    assert plain.status_code == 200 and plain.json() == expected
    assert with_org.status_code == 200 and with_org.json() == expected


@pytest.mark.asyncio
@pytest.mark.parametrize("port", [8001, 8002])
async def test_app_version_only_on_client_port(port):
    async with _client(port) as client:
        response = await client.get("/v1/app-version")
    assert response.status_code == 404


def test_version_matches_project_and_compose():
    project = tomllib.loads((ROOT / "server" / "pyproject.toml").read_text(encoding="utf-8"))
    assert project["project"]["version"] == VERSION
    compose = (ROOT / "deploy" / "docker-compose.yml").read_text(encoding="utf-8")
    assert re.search(r"PLEIADES_VERSION:-" + re.escape(VERSION) + r"\}", compose)
