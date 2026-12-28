"""Routes and service of the timed pause (spec worker-model-push-and-panel, Requirement 24).

* ``POST /pleiades/worker/pause`` and ``POST /pleiades/worker/resume`` (worker port, Worker_Token): the person at the
  machine starts and ends an Owner_Pause. The worker-port ``resume`` ends only an Owner_Pause.
* ``POST /pleiades/admin/workers/{worker_id}/pause`` and ``.../resume`` (admin port): an Admin starts an Admin_Pause on
  any worker and ends any Timed_Pause.

Both callers go through one ``PauseService``, so there is one validation of the Pause_Duration, one ``already_paused``
rule and one 8-hour cap. The Gateway clock sets the deadline: no route reads a time from the request.
Errors carry a language-neutral Error_Code. No audit record holds a token.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime
from typing import Any, Awaitable, Callable, Final, Mapping, Optional, Protocol

from fastapi import APIRouter, Depends, HTTPException, Request

from server.audit import AuditEvent, AuditSink, log_sink
from server.errors import ERROR_TABLE
from server.workers import pause as pausing
from server.workers.registry import ADMIN_ROUTE_PREFIX, WORKER_ROUTE_PREFIX, WorkerIdentity, WorkerRegistry, worker_dependency

logger = logging.getLogger(__name__)

ACTION_STARTED: Final = "worker.pause_started"
ACTION_ENDED: Final = "worker.pause_ended"
MESSAGES: Final[Mapping[str, str]] = {
    pausing.PAUSE_DURATION_REQUIRED: "A pause needs a duration: 30m, 1h, 2h, 4h or 8h.",
    pausing.INVALID_PAUSE_DURATION: "The duration must be 30m, 1h, 2h, 4h or 8h (1800, 3600, 7200, 14400 or 28800 seconds).",
    pausing.ALREADY_PAUSED: "The worker is already paused.",
    pausing.PAUSE_SET_BY_ADMIN: "An administrator paused this worker. Only an administrator can end the pause.",
    pausing.WORKER_NOT_FOUND: "No worker has this id.",
    pausing.WORKER_REVOKED: "The worker is removed.",
}


class PauseStore(Protocol):
    async def start_pause(
        self, worker_id: str, duration_seconds: int, paused_by: str
    ) -> pausing.PauseApplied | pausing.PauseRefusal: ...

    async def end_pause(
        self, worker_id: str, *, only_by: Optional[str] = None
    ) -> pausing.PauseApplied | pausing.PauseRefusal: ...


class PauseRouteError(Exception):
    def __init__(self, code: str, **details: Any) -> None:
        super().__init__(code)
        self.code = code
        self.message = MESSAGES.get(code, code)
        self.details = details


@dataclass(frozen=True, slots=True)
class PauseStarted:
    state: pausing.PauseState
    server_time: datetime

    def body(self, worker_id: str) -> dict[str, Any]:
        return {"worker_id": worker_id, **self.state.body(self.server_time), "server_time": self.server_time.isoformat()}


@dataclass(frozen=True, slots=True)
class PauseEnded:
    ended: Optional[pausing.PauseState]
    server_time: datetime

    def body(self, worker_id: str) -> dict[str, Any]:
        remaining = None if self.ended is None else self.ended.remaining(self.server_time)
        return {
            "worker_id": worker_id,
            "ended": self.ended is not None,
            "remaining_seconds": remaining,
            "server_time": self.server_time.isoformat(),
        }


class PauseService:
    """``notify(worker_id)`` runs after a change (the hub tells the worker and refreshes the catalog)."""

    def __init__(
        self,
        store: PauseStore,
        notify: Optional[Callable[[str], Awaitable[Any]]] = None,
        *,
        audit: AuditSink = log_sink,
    ) -> None:
        self._store = store
        self._notify = notify
        self._audit = audit

    async def _after(self, worker_id: str, event: AuditEvent) -> None:
        try:
            await self._audit(event)
        except Exception:  # noqa: BLE001 - the pause is stored; an audit failure must not undo it
            logger.exception("audit of %s failed", event.action)
        if self._notify is None:
            return
        try:
            await self._notify(worker_id)
        except Exception:  # noqa: BLE001 - the worker gets the state at its next connection
            logger.exception("the pause change of worker %s could not be announced", worker_id)

    @staticmethod
    def _refusal(refusal: pausing.PauseRefusal) -> PauseRouteError:
        if refusal.code == pausing.ALREADY_PAUSED and refusal.state is not None:
            return PauseRouteError(refusal.code, remaining_seconds=refusal.state.remaining(refusal.server_time))
        return PauseRouteError(refusal.code)

    async def start(self, worker_id: str, duration: object, *, paused_by: str, actor: str, origin_ip: str = "") -> PauseStarted:
        checked = pausing.validate_pause_duration(duration)
        if isinstance(checked, pausing.PauseError):
            raise PauseRouteError(checked.code)
        result = await self._store.start_pause(worker_id, checked, paused_by)
        if isinstance(result, pausing.PauseRefusal):
            raise self._refusal(result)
        state = result.state
        if state is None:
            raise PauseRouteError(pausing.WORKER_NOT_FOUND)
        details = {"duration_seconds": state.duration_seconds, "paused_until": state.paused_until.isoformat(), "paused_by": paused_by}
        await self._after(worker_id, AuditEvent(actor, ACTION_STARTED, worker_id, origin_ip, "success", details))
        return PauseStarted(state, result.server_time)

    async def end(self, worker_id: str, *, by: str, only_by: Optional[str], actor: str, origin_ip: str = "") -> PauseEnded:
        result = await self._store.end_pause(worker_id, only_by=only_by)
        if isinstance(result, pausing.PauseRefusal):
            raise self._refusal(result)
        if result.state is None:
            return PauseEnded(None, result.server_time)
        details = {"by": by, "remaining_seconds": result.state.remaining(result.server_time), "paused_by": result.state.paused_by}
        await self._after(worker_id, AuditEvent(actor, ACTION_ENDED, worker_id, origin_ip, "success", details))
        return PauseEnded(result.state, result.server_time)


def _http(error: PauseRouteError) -> HTTPException:
    return HTTPException(
        ERROR_TABLE[error.code][0], detail={"code": error.code, "message": error.message, **error.details}
    )


async def _requested_duration(request: Request) -> object:
    """The ``duration_seconds`` of the body: ``None`` for an empty body, a value no list holds for a malformed one."""
    raw = await request.body()
    if not raw.strip():
        return None
    try:
        body = await request.json()
    except ValueError:
        return "malformed"
    return body.get("duration_seconds") if isinstance(body, dict) else "malformed"


def _origin(request: Request) -> str:
    return request.client.host if request.client else ""


def build_worker_router(registry: WorkerRegistry, service: PauseService) -> APIRouter:
    require_worker = worker_dependency(registry)
    router = APIRouter(tags=["pleiades"])

    @router.post(f"{WORKER_ROUTE_PREFIX}/pause")
    async def pause(request: Request, worker: WorkerIdentity = Depends(require_worker)) -> dict[str, Any]:
        duration = await _requested_duration(request)
        try:
            started = await service.start(
                worker.id, duration, paused_by=pausing.PAUSED_BY_OWNER, actor=worker.owner_user_id or worker.id, origin_ip=_origin(request)
            )
        except PauseRouteError as error:
            raise _http(error) from None
        return started.body(worker.id)

    @router.post(f"{WORKER_ROUTE_PREFIX}/resume")
    async def resume(request: Request, worker: WorkerIdentity = Depends(require_worker)) -> dict[str, Any]:
        try:
            ended = await service.end(
                worker.id, by=pausing.PAUSED_BY_OWNER, only_by=pausing.PAUSED_BY_OWNER,
                actor=worker.owner_user_id or worker.id, origin_ip=_origin(request),
            )  # fmt: skip
        except PauseRouteError as error:
            raise _http(error) from None
        return ended.body(worker.id)

    return router


def build_admin_router(service: PauseService, *, admin_dependency: Optional[Callable[..., Any]] = None) -> APIRouter:
    if admin_dependency is None:
        from server.auth.ip_allowlist import _default_admin_dependency  # noqa: PLC0415

        admin_dependency = _default_admin_dependency()
    router = APIRouter(tags=["pleiades"])

    @router.post(f"{ADMIN_ROUTE_PREFIX}/{{worker_id}}/pause")
    async def pause(worker_id: str, request: Request, actor: str = Depends(admin_dependency)) -> dict[str, Any]:
        duration = await _requested_duration(request)
        try:
            started = await service.start(worker_id, duration, paused_by=pausing.PAUSED_BY_ADMIN, actor=actor, origin_ip=_origin(request))
        except PauseRouteError as error:
            raise _http(error) from None
        return started.body(worker_id)

    @router.post(f"{ADMIN_ROUTE_PREFIX}/{{worker_id}}/resume")
    async def resume(worker_id: str, request: Request, actor: str = Depends(admin_dependency)) -> dict[str, Any]:
        try:
            ended = await service.end(worker_id, by=pausing.PAUSED_BY_ADMIN, only_by=None, actor=actor, origin_ip=_origin(request))
        except PauseRouteError as error:
            raise _http(error) from None
        return ended.body(worker_id)

    return router


__all__ = ["PauseRouteError", "PauseService", "build_admin_router", "build_worker_router"]
