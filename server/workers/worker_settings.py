"""Worker settings actions of the Admin (spec worker-model-push-and-panel, Requirement 18).

This module holds the removal of a worker: ``DELETE /pleiades/admin/workers/{worker_id}``. Admin pause and resume share
the validation of the timed pause and are added with it. There is no admin route for the Use_Scope: it stays the
choice of the Owner (Requirement 18.4).

Removal revokes the Worker_Token, sets the state to ``revoked`` and closes a live connection. Jobs, usage and
Model_Operations stay (Requirement 18.7). When the worker has an Active_Push, the push is cancelled first, so the audit
log shows both events (Requirement 18.8). The Owner is not told (Requirement 18.10).
"""

from __future__ import annotations

import logging
from dataclasses import dataclass
from typing import Any, Awaitable, Callable, Mapping, Optional, Protocol

from fastapi import APIRouter, Depends, HTTPException, Request

from server.audit import AuditEvent, AuditSink, log_sink
from server.errors import ERROR_TABLE
from server.workers.model_operations import ModelOperation
from server.workers.model_push import WorkerSnapshot

logger = logging.getLogger(__name__)

WORKER_NOT_FOUND = "worker_not_found"
WORKER_REVOKED = "worker_revoked"
MESSAGES: Mapping[str, str] = {
    WORKER_NOT_FOUND: "No worker has this id.",
    WORKER_REVOKED: "The worker is already removed.",
}
ACTION_REMOVED = "worker.removed"


class SettingsError(Exception):
    """A refusal with a language-neutral Error_Code of ``server.admin.error_codes``."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code
        self.message = MESSAGES.get(code, code)


class WorkerSource(Protocol):
    async def snapshot(self, worker_id: str) -> Optional[WorkerSnapshot]: ...


class PushControl(Protocol):
    async def active_push(self, worker_id: str) -> Optional[ModelOperation]: ...

    async def cancel(self, worker_id: str, operation_id: int, *, actor: str, origin_ip: str = "") -> ModelOperation: ...


@dataclass(frozen=True)
class Removal:
    worker_id: str
    cancelled: Optional[ModelOperation] = None

    def body(self) -> dict[str, Any]:
        return {
            "worker_id": self.worker_id,
            "state": "revoked",
            "cancelled_operation": None if self.cancelled is None else self.cancelled.body(),
        }


class WorkerSettingsService:
    """``revoke`` revokes a worker by id and tells whether it did. ``drop`` closes a live connection."""

    def __init__(
        self,
        workers: WorkerSource,
        pushes: PushControl,
        revoke: Callable[[str], Awaitable[bool]],
        drop: Callable[[str], Awaitable[bool]],
        *,
        audit: AuditSink = log_sink,
    ) -> None:
        self._workers = workers
        self._pushes = pushes
        self._revoke = revoke
        self._drop = drop
        self._audit = audit

    async def _record(
        self, action: str, worker_id: str, actor: str, origin_ip: str, result: str, details: Mapping[str, Any]
    ) -> None:
        try:
            await self._audit(AuditEvent(actor, action, worker_id, origin_ip, result, dict(details)))
        except Exception:  # noqa: BLE001 - an audit failure must not undo a removal
            logger.exception("audit of %s failed", action)

    async def _refuse(self, code: str, worker_id: str, actor: str, origin_ip: str) -> SettingsError:
        await self._record(ACTION_REMOVED, worker_id, actor, origin_ip, "refused", {"code": code})
        return SettingsError(code)

    async def remove(self, worker_id: str, *, actor: str, origin_ip: str = "") -> Removal:
        snapshot = await self._workers.snapshot(worker_id)
        if snapshot is None:
            raise await self._refuse(WORKER_NOT_FOUND, worker_id, actor, origin_ip)
        if snapshot.state == "revoked":
            raise await self._refuse(WORKER_REVOKED, worker_id, actor, origin_ip)
        active = await self._pushes.active_push(worker_id)
        cancelled = (
            await self._pushes.cancel(worker_id, active.id, actor=actor, origin_ip=origin_ip) if active is not None else None
        )
        if not await self._revoke(worker_id):
            raise await self._refuse(WORKER_REVOKED, worker_id, actor, origin_ip)
        try:
            await self._drop(worker_id)
        except Exception:  # noqa: BLE001 - the token is revoked already; the connection ends at its next message
            logger.exception("the connection of worker %s could not be closed", worker_id)
        details: dict[str, Any] = {"agent_version": snapshot.agent_version or "unknown"}
        if snapshot.owner_user_id:
            details["owner_user_id"] = snapshot.owner_user_id
        if cancelled is not None:
            details.update(cancelled_operation_id=cancelled.id, cancelled_model=cancelled.model)
        await self._record(ACTION_REMOVED, worker_id, actor, origin_ip, "success", details)
        return Removal(worker_id, cancelled)


def build_router(service: WorkerSettingsService, *, admin_dependency: Optional[Callable[..., Any]] = None) -> APIRouter:
    if admin_dependency is None:
        from server.auth.ip_allowlist import _default_admin_dependency  # noqa: PLC0415

        admin_dependency = _default_admin_dependency()
    router = APIRouter(tags=["pleiades"])

    @router.delete("/pleiades/admin/workers/{worker_id}")
    async def remove(worker_id: str, request: Request, actor: str = Depends(admin_dependency)) -> dict[str, Any]:
        origin = request.client.host if request.client else ""
        try:
            removal = await service.remove(worker_id, actor=actor, origin_ip=origin)
        except SettingsError as error:
            raise HTTPException(ERROR_TABLE[error.code][0], detail={"code": error.code, "message": error.message}) from None
        return removal.body()

    return router


__all__ = ["Removal", "SettingsError", "WorkerSettingsService", "build_router"]
