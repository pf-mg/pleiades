"""Admin IP allowlist, the worker range filter and the ``/pleiades/admin/ip-allowlist`` routes.

* ``AdminIpList.allows(ip)`` uses the entries of ``pleiades.admin_ip_allowlist`` or, while the
  table is empty, the ranges of ``PLEIADES_ADMIN_BOOTSTRAP_RANGES``. The list is cached and the
  cache is dropped on every change made through this class, so the next request sees it.
* ``IpRestrictionMiddleware`` answers 403 on the admin listener to origins outside the list, and
  on the worker listener to origins outside ``PLEIADES_WORKER_ALLOWED_RANGES`` (when set). The
  client listener is never restricted. ``/health`` and the liveness and readiness probes are exempt so container health checks work.
  The 403 body is the same for every path, so it does not reveal whether a route exists.
* The matcher is the one used for the Rocket Web addresses (``ipaddress``, IPv4-mapped IPv6
  addresses are normalized to IPv4).

The module does not import the gateway at import time, so it can be tested alone.
"""

from __future__ import annotations

import asyncio
import ipaddress
import logging
import os
import time
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Awaitable, Callable, Mapping, Optional, Protocol, Sequence, Union

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from server.audit import AuditEvent, AuditSink, log_sink
from server.auth.custom_auth import IpNetwork, address_allowed, fold_mapped_network, parse_addresses
from server.config import ADMIN, WORKER
from server.errors import error_response

logger = logging.getLogger(__name__)

ROUTE_PREFIX = "/pleiades/admin/ip-allowlist"
HEALTH_PATHS = frozenset({"/health", "/health/liveliness", "/health/liveness", "/health/readiness"})
MAX_DESCRIPTION = 200
DEFAULT_CACHE_SECONDS = 60.0


class DuplicateEntry(Exception):
    """The range is already in the list."""


@dataclass(frozen=True)
class Entry:
    id: int
    cidr: str
    description: str
    created_by: str
    created_at: Optional[datetime] = None

    def as_json(self) -> dict[str, Any]:
        return {
            "id": self.id,
            "cidr": self.cidr,
            "description": self.description,
            "created_by": self.created_by,
            "created_at": self.created_at.isoformat() if self.created_at else None,
        }


def normalize_cidr(raw: str) -> IpNetwork:
    """Parse an address or range. A host address becomes a /32 or /128.

    A range inside the IPv4-mapped block is stored as the IPv4 range it stands for, because
    the matcher normalizes mapped origin addresses to IPv4. Raises ``ValueError``.
    """
    return fold_mapped_network(ipaddress.ip_network(raw.strip(), strict=False))


# --- storage -----------------------------------------------------------------------------


class AllowlistStore(Protocol):
    async def list_entries(self) -> list[Entry]: ...

    async def add(self, cidr: str, description: str, created_by: str) -> Entry: ...

    async def remove(self, entry_id: int) -> Optional[Entry]: ...


class MemoryAllowlistStore:
    """In-process store, for tests and for a gateway started without a database."""

    def __init__(self, entries: Sequence[Entry] = ()) -> None:
        self._entries: list[Entry] = list(entries)
        self._next = max((e.id for e in entries), default=0) + 1

    async def list_entries(self) -> list[Entry]:
        return list(self._entries)

    async def add(self, cidr: str, description: str, created_by: str) -> Entry:
        if any(e.cidr == cidr for e in self._entries):
            raise DuplicateEntry(cidr)
        entry = Entry(self._next, cidr, description, created_by, datetime.now().astimezone())
        self._next += 1
        self._entries.append(entry)
        return entry

    async def remove(self, entry_id: int) -> Optional[Entry]:
        for entry in self._entries:
            if entry.id == entry_id:
                self._entries.remove(entry)
                return entry
        return None


class PostgresAllowlistStore:
    """``pleiades.admin_ip_allowlist`` through SQLAlchemy and psycopg, run in a worker thread."""

    _TABLE = '"pleiades"."admin_ip_allowlist"'

    def __init__(self, database_url: str) -> None:
        from sqlalchemy import create_engine  # noqa: PLC0415

        from server.database import sqlalchemy_url  # noqa: PLC0415

        self._engine = create_engine(sqlalchemy_url(database_url), pool_pre_ping=True, pool_size=2, max_overflow=0)

    @staticmethod
    def _entry(row: Any) -> Entry:
        return Entry(int(row.id), row.cidr, row.description, row.created_by, row.created_at)

    async def list_entries(self) -> list[Entry]:
        return await asyncio.to_thread(self._list)

    def _list(self) -> list[Entry]:
        from sqlalchemy import text  # noqa: PLC0415

        with self._engine.connect() as conn:
            rows = conn.execute(text(f"SELECT id, cidr, description, created_by, created_at FROM {self._TABLE} ORDER BY id"))
            return [self._entry(row) for row in rows]

    async def add(self, cidr: str, description: str, created_by: str) -> Entry:
        return await asyncio.to_thread(self._add, cidr, description, created_by)

    def _add(self, cidr: str, description: str, created_by: str) -> Entry:
        from sqlalchemy import text  # noqa: PLC0415

        with self._engine.begin() as conn:
            row = conn.execute(
                text(
                    f"INSERT INTO {self._TABLE} (cidr, description, created_by) VALUES (:cidr, :description, :by) "
                    "ON CONFLICT (cidr) DO NOTHING RETURNING id, cidr, description, created_by, created_at"
                ),
                {"cidr": cidr, "description": description, "by": created_by},
            ).first()
        if row is None:
            raise DuplicateEntry(cidr)
        return self._entry(row)

    async def remove(self, entry_id: int) -> Optional[Entry]:
        return await asyncio.to_thread(self._remove, entry_id)

    def _remove(self, entry_id: int) -> Optional[Entry]:
        from sqlalchemy import text  # noqa: PLC0415

        with self._engine.begin() as conn:
            row = conn.execute(
                text(f"DELETE FROM {self._TABLE} WHERE id = :id RETURNING id, cidr, description, created_by, created_at"),
                {"id": entry_id},
            ).first()
        return self._entry(row) if row is not None else None


# --- the list ----------------------------------------------------------------------------


class AdminIpList:
    """Cached allowlist. Changes go through ``add`` and ``remove``, which drop the cache."""

    def __init__(
        self,
        store: AllowlistStore,
        bootstrap: Sequence[IpNetwork] = (),
        *,
        cache_seconds: float = DEFAULT_CACHE_SECONDS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._store = store
        self.bootstrap: tuple[IpNetwork, ...] = tuple(bootstrap)
        self._cache_seconds = cache_seconds
        self._clock = clock
        self._networks: Optional[tuple[IpNetwork, ...]] = None
        self._expires = 0.0
        self._generation = 0

    @classmethod
    def from_env(cls, env: Optional[Mapping[str, str]] = None) -> "AdminIpList":
        env = os.environ if env is None else env
        bootstrap = parse_addresses(env.get("PLEIADES_ADMIN_BOOTSTRAP_RANGES"))
        database_url = env.get("DATABASE_URL")
        if database_url:
            store: AllowlistStore = PostgresAllowlistStore(database_url)
        else:
            logger.warning("DATABASE_URL is not set: the admin IP allowlist is kept in memory only")
            store = MemoryAllowlistStore()
        return cls(store, bootstrap)

    def invalidate(self) -> None:
        self._generation += 1
        self._networks = None

    async def networks(self) -> tuple[IpNetwork, ...]:
        """Effective ranges: the stored entries, or the bootstrap ranges while there are none."""
        if self._networks is not None and self._clock() < self._expires:
            return self._networks
        generation = self._generation
        entries = await self._store.list_entries()
        networks = tuple(ipaddress.ip_network(e.cidr, strict=False) for e in entries) if entries else self.bootstrap
        if generation == self._generation:
            self._networks, self._expires = networks, self._clock() + self._cache_seconds
        return networks

    async def allows(self, ip: Optional[str]) -> bool:
        return address_allowed(ip, await self.networks())

    async def entries(self) -> list[Entry]:
        return await self._store.list_entries()

    async def add(self, cidr: str, description: str, created_by: str) -> Entry:
        try:
            return await self._store.add(cidr, description, created_by)
        finally:
            self.invalidate()

    async def remove(self, entry_id: int) -> Optional[Entry]:
        try:
            return await self._store.remove(entry_id)
        finally:
            self.invalidate()


# --- middleware --------------------------------------------------------------------------


def source_allowed(origin: Optional[str], ranges: Sequence[IpNetwork]) -> bool:
    """Source filter of the worker listener: any address when no range is configured, else only inside a range."""
    return not ranges or address_allowed(origin, ranges)


class IpRestrictionMiddleware:
    """403 for origins outside the admin list (admin listener) or the worker ranges (worker listener).

    The origin is the ASGI ``client`` address, which uvicorn rewrites from ``X-Forwarded-For``
    only when the connection comes from ``PLEIADES_TRUSTED_PROXY``. A request with no origin is refused.
    """

    def __init__(
        self,
        app: Any,
        port_to_listener: Mapping[int, str],
        admin_list: Optional[AdminIpList] = None,
        worker_ranges: Sequence[IpNetwork] = (),
    ) -> None:
        self.app = app
        self.port_to_listener = dict(port_to_listener)
        self.admin_list = admin_list
        self.worker_ranges = tuple(worker_ranges)

    async def __call__(self, scope: dict, receive: Callable, send: Callable) -> None:
        if scope["type"] not in ("http", "websocket") or scope.get("path", "") in HEALTH_PATHS:
            await self.app(scope, receive, send)
            return
        server = scope.get("server")
        port = server[1] if server and len(server) >= 2 else None
        listener = self.port_to_listener.get(port) if isinstance(port, int) else None
        client = scope.get("client")
        origin = client[0] if client else None
        if listener == ADMIN and self.admin_list is not None:
            allowed = await self._admin_allows(origin)
        elif listener == WORKER and self.worker_ranges:
            allowed = source_allowed(origin, self.worker_ranges)
        else:
            allowed = True
        if allowed:
            await self.app(scope, receive, send)
            return
        logger.warning("refused origin on the %s listener", listener)
        if scope["type"] == "websocket":
            await send({"type": "websocket.close", "code": 1008})
            return
        response = error_response("forbidden", "Forbidden.", chat=False)
        await response(scope, receive, send)

    async def _admin_allows(self, origin: Optional[str]) -> bool:
        try:
            assert self.admin_list is not None
            return await self.admin_list.allows(origin)
        except Exception:  # noqa: BLE001 - fail closed when the list cannot be read
            logger.exception("admin IP allowlist could not be read; refusing the request")
            return False


# --- routes ------------------------------------------------------------------------------


class EntryIn(BaseModel):
    cidr: str = Field(min_length=1, max_length=64)
    description: str = Field(min_length=1, max_length=MAX_DESCRIPTION)


AdminDependency = Callable[..., Union[str, Awaitable[str]]]


def _default_admin_dependency() -> AdminDependency:
    """Dependency that accepts only a gateway admin (master key or admin session). Returns the actor."""
    from litellm.proxy._types import LitellmUserRoles  # noqa: PLC0415
    from litellm.proxy.auth.user_api_key_auth import user_api_key_auth  # noqa: PLC0415

    async def require_admin(auth: Any = Depends(user_api_key_auth)) -> str:
        if getattr(auth, "user_role", None) != LitellmUserRoles.PROXY_ADMIN:
            raise HTTPException(403, detail={"code": "forbidden", "message": "Administrator access required."})
        return str(getattr(auth, "user_email", None) or getattr(auth, "user_id", None) or "admin")

    return require_admin


def _origin(request: Request) -> str:
    return request.client.host if request.client else ""


def build_router(
    admin_list: AdminIpList,
    *,
    admin_dependency: Optional[AdminDependency] = None,
    audit: AuditSink = log_sink,
) -> APIRouter:
    """Routes to list, add and remove allowlist entries. Administrators only."""
    require_admin = admin_dependency or _default_admin_dependency()
    router = APIRouter(prefix=ROUTE_PREFIX, tags=["pleiades"])

    async def record(request: Request, actor: str, action: str, target: str, result: str, **details: Any) -> None:
        await audit(AuditEvent(actor, action, target, _origin(request), result, details))

    @router.get("")
    async def list_entries(request: Request, actor: str = Depends(require_admin)) -> dict[str, Any]:
        entries = await admin_list.entries()
        return {
            "entries": [e.as_json() for e in entries],
            "using_bootstrap": not entries,
            "bootstrap_ranges": [str(n) for n in admin_list.bootstrap],
            "client_ip": _origin(request),
        }

    @router.post("", status_code=201)
    async def add_entry(body: EntryIn, request: Request, actor: str = Depends(require_admin)) -> dict[str, Any]:
        try:
            cidr = str(normalize_cidr(body.cidr))
        except ValueError:
            raise HTTPException(400, detail={"code": "invalid_request", "message": "Invalid IP address or range."}) from None
        description = body.description.strip()
        if not description:
            raise HTTPException(400, detail={"code": "invalid_request", "message": "A description is required."})
        try:
            entry = await admin_list.add(cidr, description, actor)
        except DuplicateEntry:
            raise HTTPException(409, detail={"code": "conflict", "message": "The range is already in the list."}) from None
        await record(request, actor, "ip_allowlist.add", cidr, "success", description=description)
        return entry.as_json()

    @router.delete("/{entry_id}")
    async def remove_entry(
        entry_id: int,
        request: Request,
        confirm_self_removal: bool = False,
        actor: str = Depends(require_admin),
    ) -> dict[str, Any]:
        current = next((e for e in await admin_list.entries() if e.id == entry_id), None)
        if current is None:
            raise HTTPException(404, detail={"code": "not_found", "message": "Entry not found."})
        covers_session = address_allowed(_origin(request), [ipaddress.ip_network(current.cidr, strict=False)])
        if covers_session and not confirm_self_removal:
            raise HTTPException(
                409,
                detail={
                    "code": "confirmation_required",
                    "message": "This entry covers your own address. Removing it can lock you out.",
                    "confirm_with": "confirm_self_removal=true",
                },
            )
        removed = await admin_list.remove(entry_id)
        if removed is None:
            raise HTTPException(404, detail={"code": "not_found", "message": "Entry not found."})
        await record(request, actor, "ip_allowlist.remove", removed.cidr, "success", self_removal=covers_session)
        return removed.as_json()

    return router
