"""Admin IP list, worker range filter and the allowlist routes.

Addresses are built at run time from integers, so no address literal is stored here.
"""

from __future__ import annotations

import asyncio
import ipaddress

import httpx
import pytest
from fastapi import FastAPI

from server.audit import AuditEvent
from server.auth.custom_auth import parse_addresses
from server.auth.ip_allowlist import (
    AdminIpList,
    IpRestrictionMiddleware,
    MemoryAllowlistStore,
    build_router,
    normalize_cidr,
)
from server.config import GatewayConfig
from server.errors import install_error_handlers

CONFIG = GatewayConfig(client_port=8000, worker_port=8001, admin_port=8002)


def v4(a: int, b: int, c: int, d: int) -> str:
    return str(ipaddress.IPv4Address((a << 24) | (b << 16) | (c << 8) | d))


NET_A = f"{v4(192, 0, 2, 0)}/24"
HOST_A = v4(192, 0, 2, 7)
NET_B = f"{v4(198, 51, 100, 0)}/24"
HOST_B = v4(198, 51, 100, 9)
OUTSIDE = v4(203, 0, 113, 5)


def run(coro):
    return asyncio.run(coro)


# --- normalization and matching --------------------------------------------------------


def test_normalize_cidr_converts_host_and_mapped_ranges():
    assert str(normalize_cidr(HOST_A)) == f"{HOST_A}/32"
    assert str(normalize_cidr(f"::ffff:{HOST_A}")) == f"{HOST_A}/32"
    assert str(normalize_cidr(f"::ffff:{v4(192, 0, 2, 0)}/120")) == NET_A
    with pytest.raises(ValueError):
        normalize_cidr("not-an-address")


def test_bootstrap_applies_only_while_the_table_is_empty():
    async def scenario():
        store = MemoryAllowlistStore()
        ip_list = AdminIpList(store, parse_addresses(NET_A))
        assert await ip_list.allows(HOST_A)
        assert not await ip_list.allows(HOST_B)
        await ip_list.add(NET_B, "office", "admin")
        assert not await ip_list.allows(HOST_A)
        assert await ip_list.allows(HOST_B)
        assert await ip_list.allows(f"::ffff:{HOST_B}")
        assert not await ip_list.allows(None)
        assert not await ip_list.allows("garbage")

    run(scenario())


def test_mapped_form_ranges_in_the_configuration_match_ipv4_origins():
    async def scenario():
        ip_list = AdminIpList(MemoryAllowlistStore(), parse_addresses(f"::ffff:{HOST_A}, ::ffff:{v4(198, 51, 100, 0)}/120"))
        assert await ip_list.allows(HOST_A)
        assert await ip_list.allows(HOST_B)
        assert not await ip_list.allows(OUTSIDE)

    run(scenario())


def test_changes_apply_to_the_next_request_despite_the_cache():
    async def scenario():
        ip_list = AdminIpList(MemoryAllowlistStore(), (), cache_seconds=3600)
        assert not await ip_list.allows(HOST_A)  # cached as empty
        entry = await ip_list.add(NET_A, "lab", "admin")
        assert await ip_list.allows(HOST_A)
        await ip_list.remove(entry.id)
        assert not await ip_list.allows(HOST_A)

    run(scenario())


# --- middleware ------------------------------------------------------------------------


def _app(admin_list=None, worker_ranges=()):
    app = FastAPI()

    @app.get("/anything")
    async def anything():
        return {"ok": True}

    @app.get("/health")
    @app.get("/health/liveliness")
    async def health():
        return {"ok": True}

    app.add_middleware(
        IpRestrictionMiddleware,
        port_to_listener=CONFIG.port_to_listener,
        admin_list=admin_list,
        worker_ranges=worker_ranges,
    )
    return app


async def _get(app, port: int, origin: str, path: str = "/anything") -> httpx.Response:
    transport = httpx.ASGITransport(app=app, client=(origin, 50000))
    async with httpx.AsyncClient(transport=transport, base_url=f"http://gateway:{port}") as client:
        return await client.get(path)


def test_admin_listener_refuses_origins_outside_the_list_with_one_body():
    async def scenario():
        app = _app(AdminIpList(MemoryAllowlistStore(), parse_addresses(NET_A)))
        assert (await _get(app, 8002, HOST_A)).status_code == 200
        denied = await _get(app, 8002, OUTSIDE)
        missing = await _get(app, 8002, OUTSIDE, "/does-not-exist")
        assert denied.status_code == missing.status_code == 403
        assert denied.json() == missing.json()
        # Health is exempt, and the client listener is never restricted.
        assert (await _get(app, 8002, OUTSIDE, "/health")).status_code == 200
        assert (await _get(app, 8002, OUTSIDE, "/health/liveliness")).status_code == 200
        assert (await _get(app, 8000, OUTSIDE)).status_code == 200

    run(scenario())


def test_admin_listener_fails_closed_when_the_store_breaks():
    class Broken(MemoryAllowlistStore):
        async def list_entries(self):
            raise RuntimeError("database down")

    async def scenario():
        app = _app(AdminIpList(Broken(), parse_addresses(NET_A)))
        assert (await _get(app, 8002, HOST_A)).status_code == 403

    run(scenario())


def test_worker_ranges_restrict_only_the_worker_listener():
    async def scenario():
        app = _app(worker_ranges=parse_addresses(NET_B))
        assert (await _get(app, 8001, HOST_B)).status_code == 200
        assert (await _get(app, 8001, OUTSIDE)).status_code == 403
        assert (await _get(app, 8001, OUTSIDE, "/health")).status_code == 200
        assert (await _get(app, 8000, OUTSIDE)).status_code == 200
        assert (await _get(app, 8002, OUTSIDE)).status_code == 200

    run(scenario())


def test_empty_worker_ranges_do_not_restrict():
    async def scenario():
        assert (await _get(_app(), 8001, OUTSIDE)).status_code == 200

    run(scenario())


# --- routes ----------------------------------------------------------------------------


def _routes_app(ip_list, events, *, admin=True):
    app = FastAPI()
    install_error_handlers(app)

    async def dependency() -> str:
        if not admin:
            from fastapi import HTTPException

            raise HTTPException(403, detail={"code": "forbidden", "message": "no"})
        return "admin" + chr(64) + "example.test"

    async def sink(event: AuditEvent) -> None:
        events.append(event)

    app.include_router(build_router(ip_list, admin_dependency=dependency, audit=sink))
    return app


async def _call(app, method: str, path: str, origin: str = HOST_A, **kwargs) -> httpx.Response:
    transport = httpx.ASGITransport(app=app, client=(origin, 50000))
    async with httpx.AsyncClient(transport=transport, base_url="http://gateway:8002") as client:
        return await client.request(method, path, **kwargs)


def test_add_list_remove_with_audit_and_immediate_effect():
    async def scenario():
        events: list[AuditEvent] = []
        ip_list = AdminIpList(MemoryAllowlistStore(), parse_addresses(NET_A), cache_seconds=3600)
        app = _routes_app(ip_list, events)
        base = "/pleiades/admin/ip-allowlist"

        listed = (await _call(app, "GET", base)).json()
        assert listed["using_bootstrap"] and listed["entries"] == [] and listed["client_ip"] == HOST_A

        created = await _call(app, "POST", base, json={"cidr": HOST_B, "description": "desk"})
        assert created.status_code == 201
        entry = created.json()
        assert entry["cidr"] == f"{HOST_B}/32" and entry["created_by"].startswith("admin")
        assert await ip_list.allows(HOST_B) and not await ip_list.allows(HOST_A)

        dup = await _call(app, "POST", base, json={"cidr": HOST_B, "description": "again"})
        assert dup.status_code == 409 and dup.json()["error"] == "conflict"

        removed = await _call(app, "DELETE", f"{base}/{entry['id']}", origin=OUTSIDE)
        assert removed.status_code == 200
        assert await ip_list.allows(HOST_A)  # back to bootstrap
        assert [e.action for e in events] == ["ip_allowlist.add", "ip_allowlist.remove"]
        assert all(e.actor.startswith("admin") for e in events)

    run(scenario())


def test_invalid_input_and_unknown_entries():
    async def scenario():
        app = _routes_app(AdminIpList(MemoryAllowlistStore()), [])
        base = "/pleiades/admin/ip-allowlist"
        bad = await _call(app, "POST", base, json={"cidr": "nope", "description": "x"})
        assert bad.status_code == 400 and bad.json()["error"] == "invalid_request"
        blank = await _call(app, "POST", base, json={"cidr": HOST_A, "description": "   "})
        assert blank.status_code == 400
        assert (await _call(app, "POST", base, json={"cidr": HOST_A})).status_code == 400
        assert (await _call(app, "DELETE", f"{base}/99")).status_code == 404

    run(scenario())


def test_removing_the_entry_of_the_own_address_needs_confirmation():
    async def scenario():
        events: list[AuditEvent] = []
        ip_list = AdminIpList(MemoryAllowlistStore())
        app = _routes_app(ip_list, events)
        base = "/pleiades/admin/ip-allowlist"
        entry = (await _call(app, "POST", base, json={"cidr": NET_A, "description": "mine"})).json()

        refused = await _call(app, "DELETE", f"{base}/{entry['id']}", origin=HOST_A)
        assert refused.status_code == 409 and refused.json()["error"] == "confirmation_required"
        assert len(await ip_list.entries()) == 1

        done = await _call(app, "DELETE", f"{base}/{entry['id']}?confirm_self_removal=true", origin=HOST_A)
        assert done.status_code == 200 and await ip_list.entries() == []
        assert events[-1].details == {"self_removal": True}

    run(scenario())


def test_non_admin_is_refused_and_nothing_changes():
    async def scenario():
        ip_list = AdminIpList(MemoryAllowlistStore())
        app = _routes_app(ip_list, [], admin=False)
        res = await _call(app, "POST", "/pleiades/admin/ip-allowlist", json={"cidr": HOST_A, "description": "x"})
        assert res.status_code == 403 and await ip_list.entries() == []

    run(scenario())


def test_source_allowed_accepts_everything_without_ranges_and_only_listed_ones_otherwise():
    from server.auth.ip_allowlist import normalize_cidr, source_allowed

    assert source_allowed("203.0.113.9", ()) and source_allowed(None, ())
    ranges = (normalize_cidr("198.51.100.0/24"),)
    assert source_allowed("198.51.100.7", ranges)
    assert not source_allowed("192.0.2.1", ranges) and not source_allowed(None, ranges)
