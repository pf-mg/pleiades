"""Model scope, schedule and token rotation routes (spec distributed-inference-workers, Requirements 7.5, 7.8, 7.10,
7.11, 9.4, 9.8).

Admin port (admin session):

* ``GET  /pleiades/admin/workers/{worker_id}/scope``: the model authorizations and the schedule.
* ``PUT  /pleiades/admin/workers/{worker_id}/scope``: sets authorization and concurrency per model (upsert).
* ``PUT  /pleiades/admin/workers/{worker_id}/schedule``: replaces the availability schedule.
* ``POST /pleiades/admin/workers/{worker_id}/rotate``: starts a Worker_Token rotation.

Worker port (Worker_Token of a personal worker; the caller must be the owner):

* ``GET /pleiades/worker/scope``, ``PUT /pleiades/worker/scope``, ``PUT /pleiades/worker/schedule``,
  ``POST /pleiades/worker/rotate``: the same actions on the worker of the token.

Revocation needs no new route: ``DELETE /pleiades/admin/workers/{id}`` (``worker_settings``, audit ``worker.removed``)
and ``POST /pleiades/worker/unregister`` (``registry``, audit ``worker.unregister``) already revoke and are audited.

Schedule windows are UTC: ``weekday`` 0 (Monday) to 6 (Sunday), ``start_minute`` 0 to 1439 and ``end_minute`` 1 to 1440
of that day. An empty list means no schedule. The new Worker_Token is sent only in the ``token_rotate`` message of the
connection. No response and no audit record holds a token.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from datetime import timedelta
from typing import Any, Awaitable, Callable, Final, Mapping, Optional, Protocol

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from server.audit import AuditEvent, AuditSink, log_sink
from server.errors import ERROR_TABLE
from server.workers.registry import ADMIN_ROUTE_PREFIX, WORKER_ROUTE_PREFIX, Rotation, WorkerIdentity, WorkerRegistry, worker_dependency

logger = logging.getLogger(__name__)

AUTHORIZED: Final = "authorized"
NOT_AUTHORIZED: Final = "not_authorized"
MAX_MODELS: Final = 200
MAX_WINDOWS: Final = 100
MAX_MODEL_NAME: Final = 200
MAX_HOURS: Final = 24 * 365
MINUTES_PER_DAY: Final = 1440

ACTION_SCOPE: Final = "worker.scope"
ACTION_SCHEDULE: Final = "worker.schedule"
ACTION_ROTATE: Final = "worker.token_rotate"

WORKER_NOT_FOUND: Final = "worker_not_found"
WORKER_REVOKED: Final = "worker_revoked"
WORKER_OFFLINE: Final = "worker_offline"
INVALID_REQUEST: Final = "invalid_request"
FORBIDDEN: Final = "forbidden"
MESSAGES: Final[Mapping[str, str]] = {
    WORKER_NOT_FOUND: "No worker has this id.",
    WORKER_REVOKED: "The worker is removed.",
    WORKER_OFFLINE: "The worker is not connected. A rotation needs a live connection to deliver the new token.",
    FORBIDDEN: "Only the owner of a personal worker can do this.",
}


class ScopeError(Exception):
    """A refusal with an Error_Code of ``server.errors.ERROR_TABLE``."""

    def __init__(self, code: str, message: Optional[str] = None) -> None:
        super().__init__(code)
        self.code = code
        self.message = message or MESSAGES.get(code, code)


@dataclass(frozen=True, slots=True)
class ModelScope:
    model: str
    authorization: str
    max_concurrency: Optional[int] = None

    def body(self) -> dict[str, Any]:
        return {"model": self.model, "authorization": self.authorization, "max_concurrency": self.max_concurrency}


@dataclass(frozen=True, slots=True)
class Window:
    weekday: int
    start_minute: int
    end_minute: int

    def body(self) -> dict[str, int]:
        return {"weekday": self.weekday, "start_minute": self.start_minute, "end_minute": self.end_minute}


def validate_windows(windows: list[Window]) -> list[Window]:
    """Sorted windows, or ``ScopeError`` for a window out of range, empty or overlapping another of the same day."""
    if len(windows) > MAX_WINDOWS:
        raise ScopeError(INVALID_REQUEST, f"A schedule holds at most {MAX_WINDOWS} windows.")
    for w in windows:
        if not 0 <= w.weekday <= 6 or not 0 <= w.start_minute < MINUTES_PER_DAY or not 0 < w.end_minute <= MINUTES_PER_DAY:
            raise ScopeError(INVALID_REQUEST, "A window needs weekday 0-6, start_minute 0-1439 and end_minute 1-1440.")
        if w.start_minute >= w.end_minute:
            raise ScopeError(INVALID_REQUEST, "A window must end after it starts.")
    ordered = sorted(windows, key=lambda w: (w.weekday, w.start_minute))
    for first, second in zip(ordered, ordered[1:]):
        if first.weekday == second.weekday and second.start_minute < first.end_minute:
            raise ScopeError(INVALID_REQUEST, "Windows of the same day must not overlap.")
    return ordered


class ScopeStore(Protocol):
    async def list_scope(self, worker_id: str) -> list[ModelScope]: ...

    async def upsert_scope(self, worker_id: str, entries: list[ModelScope]) -> None: ...

    async def list_schedule(self, worker_id: str) -> list[Window]: ...

    async def replace_schedule(self, worker_id: str, windows: list[Window]) -> None: ...


class MemoryScopeStore:
    """In-process store, for tests and for a gateway started without a database."""

    def __init__(self) -> None:
        self.scope: dict[str, dict[str, ModelScope]] = {}
        self.schedule: dict[str, list[Window]] = {}

    async def list_scope(self, worker_id: str) -> list[ModelScope]:
        return sorted(self.scope.get(worker_id, {}).values(), key=lambda s: s.model)

    async def upsert_scope(self, worker_id: str, entries: list[ModelScope]) -> None:
        rows = self.scope.setdefault(worker_id, {})
        for entry in entries:
            rows[entry.model] = entry

    async def list_schedule(self, worker_id: str) -> list[Window]:
        return list(self.schedule.get(worker_id, []))

    async def replace_schedule(self, worker_id: str, windows: list[Window]) -> None:
        self.schedule[worker_id] = list(windows)


class PostgresScopeStore:
    """``ScopeStore`` on ``worker_model_scope`` and ``worker_schedules`` (migration 0019), run in a worker thread."""

    def __init__(self, database_url: str) -> None:
        from sqlalchemy import create_engine  # noqa: PLC0415

        from server.database import sqlalchemy_url  # noqa: PLC0415

        self._engine = create_engine(sqlalchemy_url(database_url), pool_pre_ping=True, pool_size=2, max_overflow=0)

    async def list_scope(self, worker_id: str) -> list[ModelScope]:
        return await asyncio.to_thread(self._list_scope, worker_id)

    def _list_scope(self, worker_id: str) -> list[ModelScope]:
        from sqlalchemy import text  # noqa: PLC0415

        with self._engine.connect() as conn:
            rows = conn.execute(
                text(
                    'SELECT model, "authorization" AS authorization, max_concurrency '
                    'FROM "pleiades"."worker_model_scope" WHERE worker_id = :id ORDER BY model'
                ),
                {"id": worker_id},
            ).all()
        return [ModelScope(r.model, r.authorization, r.max_concurrency) for r in rows]

    async def upsert_scope(self, worker_id: str, entries: list[ModelScope]) -> None:
        await asyncio.to_thread(self._upsert_scope, worker_id, entries)

    def _upsert_scope(self, worker_id: str, entries: list[ModelScope]) -> None:
        from sqlalchemy import text  # noqa: PLC0415

        if not entries:
            return
        with self._engine.begin() as conn:
            conn.execute(
                text(
                    'INSERT INTO "pleiades"."worker_model_scope" (worker_id, model, "authorization", max_concurrency) '
                    "VALUES (:worker_id, :model, :authorization, :max_concurrency) "
                    "ON CONFLICT (worker_id, model) DO UPDATE SET "
                    '"authorization" = EXCLUDED."authorization", max_concurrency = EXCLUDED.max_concurrency'
                ),
                [
                    {"worker_id": worker_id, "model": e.model, "authorization": e.authorization, "max_concurrency": e.max_concurrency}
                    for e in entries
                ],
            )

    async def list_schedule(self, worker_id: str) -> list[Window]:
        return await asyncio.to_thread(self._list_schedule, worker_id)

    def _list_schedule(self, worker_id: str) -> list[Window]:
        from sqlalchemy import text  # noqa: PLC0415

        with self._engine.connect() as conn:
            rows = conn.execute(
                text(
                    'SELECT weekday, start_minute, end_minute FROM "pleiades"."worker_schedules" '
                    "WHERE worker_id = :id ORDER BY weekday, start_minute"
                ),
                {"id": worker_id},
            ).all()
        return [Window(r.weekday, r.start_minute, r.end_minute) for r in rows]

    async def replace_schedule(self, worker_id: str, windows: list[Window]) -> None:
        await asyncio.to_thread(self._replace_schedule, worker_id, windows)

    def _replace_schedule(self, worker_id: str, windows: list[Window]) -> None:
        from sqlalchemy import text  # noqa: PLC0415

        with self._engine.begin() as conn:
            conn.execute(text('DELETE FROM "pleiades"."worker_schedules" WHERE worker_id = :id'), {"id": worker_id})
            if windows:
                conn.execute(
                    text(
                        'INSERT INTO "pleiades"."worker_schedules" (worker_id, weekday, start_minute, end_minute) '
                        "VALUES (:worker_id, :weekday, :start_minute, :end_minute)"
                    ),
                    [{"worker_id": worker_id, **w.body()} for w in windows],
                )


class WorkerSource(Protocol):
    async def snapshot(self, worker_id: str) -> Any:
        """An object with ``state`` and ``owner_user_id``, or ``None`` for an unknown worker."""
        ...


RotateFn = Callable[..., Awaitable[Optional[Rotation]]]


class ScopeService:
    """``rotate`` is ``WorkerHub.rotate_token``: it sends the new token to the live connection and returns the rotation."""

    def __init__(
        self, store: ScopeStore, workers: WorkerSource, rotate: Optional[RotateFn] = None, *, audit: AuditSink = log_sink
    ) -> None:
        self._store = store
        self._workers = workers
        self._rotate = rotate
        self._audit = audit

    async def _record(
        self, action: str, worker_id: str, actor: str, origin_ip: str, result: str, details: Mapping[str, Any]
    ) -> None:
        try:
            await self._audit(AuditEvent(actor, action, worker_id, origin_ip, result, dict(details)))
        except Exception:  # noqa: BLE001 - an audit failure must not undo a stored change
            logger.exception("audit of %s failed", action)

    async def _live(self, worker_id: str, action: str, actor: str, origin_ip: str) -> Any:
        snapshot = await self._workers.snapshot(worker_id)
        code = WORKER_NOT_FOUND if snapshot is None else WORKER_REVOKED if snapshot.state == "revoked" else None
        if code is not None:
            await self._record(action, worker_id, actor, origin_ip, "refused", {"code": code})
            raise ScopeError(code)
        return snapshot

    async def show(self, worker_id: str, *, actor: str, origin_ip: str = "") -> dict[str, Any]:
        await self._live(worker_id, ACTION_SCOPE, actor, origin_ip)
        return {
            "worker_id": worker_id,
            "models": [s.body() for s in await self._store.list_scope(worker_id)],
            "schedule": [w.body() for w in await self._store.list_schedule(worker_id)],
        }

    async def set_scope(self, worker_id: str, entries: list[ModelScope], *, actor: str, origin_ip: str = "") -> dict[str, Any]:
        await self._live(worker_id, ACTION_SCOPE, actor, origin_ip)
        merged = {e.model: e for e in entries}  # the last entry of a model wins
        await self._store.upsert_scope(worker_id, list(merged.values()))
        details = {
            "models": sorted(merged),
            "authorized": sorted(m for m, e in merged.items() if e.authorization == AUTHORIZED),
            "not_authorized": sorted(m for m, e in merged.items() if e.authorization == NOT_AUTHORIZED),
            "max_concurrency": {m: e.max_concurrency for m, e in sorted(merged.items()) if e.max_concurrency is not None},
        }
        await self._record(ACTION_SCOPE, worker_id, actor, origin_ip, "success", details)
        return await self.show(worker_id, actor=actor, origin_ip=origin_ip)

    async def set_schedule(self, worker_id: str, windows: list[Window], *, actor: str, origin_ip: str = "") -> dict[str, Any]:
        await self._live(worker_id, ACTION_SCHEDULE, actor, origin_ip)
        try:
            ordered = validate_windows(windows)
        except ScopeError as error:
            await self._record(ACTION_SCHEDULE, worker_id, actor, origin_ip, "refused", {"code": error.code})
            raise
        await self._store.replace_schedule(worker_id, ordered)
        await self._record(ACTION_SCHEDULE, worker_id, actor, origin_ip, "success", {"windows": [w.body() for w in ordered]})
        return {"worker_id": worker_id, "schedule": [w.body() for w in ordered]}

    async def rotate(
        self,
        worker_id: str,
        *,
        overlap_hours: Optional[float] = None,
        expires_in_hours: Optional[float] = None,
        actor: str,
        origin_ip: str = "",
    ) -> dict[str, Any]:
        await self._live(worker_id, ACTION_ROTATE, actor, origin_ip)
        rotation = None
        if self._rotate is not None:
            rotation = await self._rotate(
                worker_id,
                overlap=None if overlap_hours is None else timedelta(hours=overlap_hours),
                expires_in=None if expires_in_hours is None else timedelta(hours=expires_in_hours),
            )
        if rotation is None:
            await self._record(ACTION_ROTATE, worker_id, actor, origin_ip, "refused", {"code": WORKER_OFFLINE})
            raise ScopeError(WORKER_OFFLINE)
        details = {
            "overlap_ends_at": rotation.overlap_ends_at.isoformat(),
            "expires_at": rotation.expires_at.isoformat() if rotation.expires_at else None,
        }
        await self._record(ACTION_ROTATE, worker_id, actor, origin_ip, "success", details)
        return {"worker_id": worker_id, "rotated": True, **details}  # the token is never in the response


class ModelScopeIn(BaseModel):
    model: str = Field(min_length=1, max_length=MAX_MODEL_NAME)
    authorization: str = Field(pattern=f"^({AUTHORIZED}|{NOT_AUTHORIZED})$")
    max_concurrency: Optional[int] = Field(default=None, ge=1, le=1024)


class ScopeIn(BaseModel):
    models: list[ModelScopeIn] = Field(max_length=MAX_MODELS)


class WindowIn(BaseModel):
    weekday: int
    start_minute: int
    end_minute: int


class ScheduleIn(BaseModel):
    windows: list[WindowIn] = Field(max_length=MAX_WINDOWS)


class RotateIn(BaseModel):
    overlap_hours: Optional[float] = Field(default=None, gt=0, lt=MAX_HOURS)
    expires_in_hours: Optional[float] = Field(default=None, gt=0, lt=MAX_HOURS)


def _entries(body: ScopeIn) -> list[ModelScope]:
    entries = [ModelScope(m.model.strip(), m.authorization, m.max_concurrency) for m in body.models]
    if any(not e.model for e in entries):
        raise ScopeError(INVALID_REQUEST, "A model name must not be empty.")
    return entries


def _http(error: ScopeError) -> HTTPException:
    return HTTPException(ERROR_TABLE[error.code][0], detail={"code": error.code, "message": error.message})


def _origin(request: Request) -> str:
    return request.client.host if request.client else ""


def _routes(router: APIRouter, prefix: str, service: ScopeService, target: Callable[..., Any]) -> None:
    """The four routes under ``prefix``. ``target`` is a dependency that yields ``(worker_id, actor)``."""

    @router.get(f"{prefix}/scope")
    async def show(request: Request, who: tuple[str, str] = Depends(target)) -> dict[str, Any]:
        try:
            return await service.show(who[0], actor=who[1], origin_ip=_origin(request))
        except ScopeError as error:
            raise _http(error) from None

    @router.put(f"{prefix}/scope")
    async def put_scope(body: ScopeIn, request: Request, who: tuple[str, str] = Depends(target)) -> dict[str, Any]:
        try:
            return await service.set_scope(who[0], _entries(body), actor=who[1], origin_ip=_origin(request))
        except ScopeError as error:
            raise _http(error) from None

    @router.put(f"{prefix}/schedule")
    async def put_schedule(body: ScheduleIn, request: Request, who: tuple[str, str] = Depends(target)) -> dict[str, Any]:
        windows = [Window(w.weekday, w.start_minute, w.end_minute) for w in body.windows]
        try:
            return await service.set_schedule(who[0], windows, actor=who[1], origin_ip=_origin(request))
        except ScopeError as error:
            raise _http(error) from None

    @router.post(f"{prefix}/rotate")
    async def rotate(request: Request, body: Optional[RotateIn] = None, who: tuple[str, str] = Depends(target)) -> dict[str, Any]:
        body = body or RotateIn()
        try:
            return await service.rotate(
                who[0],
                overlap_hours=body.overlap_hours,
                expires_in_hours=body.expires_in_hours,
                actor=who[1],
                origin_ip=_origin(request),
            )
        except ScopeError as error:
            raise _http(error) from None


def build_admin_router(service: ScopeService, *, admin_dependency: Optional[Callable[..., Any]] = None) -> APIRouter:
    if admin_dependency is None:
        from server.auth.ip_allowlist import _default_admin_dependency  # noqa: PLC0415

        admin_dependency = _default_admin_dependency()
    admin = admin_dependency

    async def target(worker_id: str, actor: str = Depends(admin)) -> tuple[str, str]:
        return worker_id, actor

    router = APIRouter(tags=["pleiades"])
    _routes(router, f"{ADMIN_ROUTE_PREFIX}/{{worker_id}}", service, target)
    return router


def build_worker_router(registry: WorkerRegistry, service: ScopeService) -> APIRouter:
    """Owner routes: the Worker_Token names the worker, and the worker must be personal (it has an owner)."""
    require_worker = worker_dependency(registry)

    async def target(worker: WorkerIdentity = Depends(require_worker)) -> tuple[str, str]:
        if not worker.owner_user_id:
            raise _http(ScopeError(FORBIDDEN))
        return worker.id, worker.owner_user_id

    router = APIRouter(tags=["pleiades"])
    _routes(router, WORKER_ROUTE_PREFIX, service, target)
    return router


__all__ = [
    "MemoryScopeStore",
    "ModelScope",
    "PostgresScopeStore",
    "ScopeError",
    "ScopeService",
    "Window",
    "build_admin_router",
    "build_worker_router",
    "validate_windows",
]
