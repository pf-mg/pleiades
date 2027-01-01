"""``GET /pleiades/admin/workers/{worker_id}/safety-events``: the recent safety events of one worker (spec
distributed-inference-workers, task 15.4).

Read-only and admin-only. The events are the ``safety_event`` messages the worker reported, kept in
``pleiades.worker_safety_events`` (migration 0017, the 200 most recent per worker). An event holds a kind, a model name
and numbers, never prompt text. The answer is newest first and holds at most ``EVENT_LIMIT`` events. An unknown worker is
a 404 ``worker_not_found``. A revoked worker is still answered, because its history is kept.
"""
from __future__ import annotations

from typing import Any, Callable, Optional, Protocol

from fastapi import APIRouter, Depends, HTTPException

from server.errors import ERROR_TABLE

EVENT_LIMIT = 50


class SafetyEventsReader(Protocol):
    async def safety_events(self, worker_id: str, limit: int) -> Optional[list[dict[str, Any]]]:
        """The latest events of the worker, newest first, or ``None`` for an unknown worker."""
        ...


class SafetyEventsService:
    def __init__(self, reader: SafetyEventsReader, *, limit: int = EVENT_LIMIT) -> None:
        self._reader = reader
        self._limit = limit

    async def events(self, worker_id: str) -> Optional[dict[str, Any]]:
        rows = await self._reader.safety_events(worker_id, self._limit)
        if rows is None:
            return None
        return {"worker_id": worker_id, "events": rows[: self._limit], "limit": self._limit}


def build_router(service: SafetyEventsService, *, admin_dependency: Optional[Callable[..., Any]] = None) -> APIRouter:
    if admin_dependency is None:
        from server.auth.ip_allowlist import _default_admin_dependency  # noqa: PLC0415

        admin_dependency = _default_admin_dependency()
    router = APIRouter(tags=["pleiades"])

    @router.get("/pleiades/admin/workers/{worker_id}/safety-events")
    async def safety_events(worker_id: str, _actor: str = Depends(admin_dependency)) -> dict[str, Any]:
        body = await service.events(worker_id)
        if body is None:
            raise HTTPException(
                ERROR_TABLE["worker_not_found"][0],
                detail={"code": "worker_not_found", "message": "No worker has this id."},
            )
        return body

    return router


__all__ = ["EVENT_LIMIT", "SafetyEventsService", "build_router"]
