"""``GET /pleiades/admin/workers/{worker_id}/detail``: the Worker_Detail data (spec worker-model-push-and-panel,
Requirement 17.11).

One admin-only route that answers, for one worker: identity, hardware, the joined installed, allocated and announced
models with their Fit_Status, the Active_Push, the latest 50 Model_Operations, the latest 10 update attempts, the
latest 20 jobs and the latest measurements. An unknown worker is a 404 ``worker_not_found``. A revoked worker is still
answered, because its history is kept (Requirement 18.7).

The answer carries no token hash and no job payload. The Owner is the ``owner_user_id`` with an e-mail label.
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Mapping, Optional, Protocol

from fastapi import APIRouter, Depends, HTTPException

from server.admin.worker_models_join import join_worker_models
from server.admin.worker_rows import pause_summary, push_progress, use_scope, vram_figures
from server.errors import ERROR_TABLE
from server.governance.allocation import ACTIVE, PENDING_OWNER
from server.workers.model_operations import ModelOperation

OPERATION_LIMIT = 50
UPDATE_LIMIT = 10
JOB_LIMIT = 20
MEASUREMENT_LIMIT = 100
USAGE_DAYS = 30


class DetailReader(Protocol):
    async def worker(self, worker_id: str, local_since: datetime) -> Optional[dict[str, Any]]: ...

    async def worker_jobs(self, worker_id: str, limit: int) -> list[dict[str, Any]]: ...

    async def benchmarks(self, model: Optional[str], worker_id: Optional[str]) -> list[dict[str, Any]]: ...


class Allocations(Protocol):
    async def list_for(self, worker_id: str) -> list[Any]: ...


class Operations(Protocol):
    async def operations(self, worker_id: str, limit: int = ...) -> list[ModelOperation]: ...

    async def active_push(self, worker_id: str) -> Optional[ModelOperation]: ...


class Inventory(Protocol):
    def installed_inventory(self, worker_id: str) -> Optional[dict[str, Optional[int]]]: ...

    def is_connected(self, worker_id: str) -> bool: ...


def _disk_free(hardware: Any) -> Optional[int]:
    value = hardware.get("disk_free_bytes") if isinstance(hardware, Mapping) else None
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None


class WorkerDetailService:
    """Reads the six sources of the Worker_Detail. ``updates`` is an ``AgentUpdateService`` (optional)."""

    def __init__(
        self,
        reader: DetailReader,
        allocations: Allocations,
        operations: Operations,
        inventory: Inventory,
        updates: Optional[Any] = None,
        *,
        reserve_gb: float = 0.0,
        clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
    ) -> None:
        self._reader = reader
        self._allocations = allocations
        self._operations = operations
        self._inventory = inventory
        self._updates = updates
        self._reserve_gb = reserve_gb
        self._clock = clock

    async def detail(self, worker_id: str) -> Optional[dict[str, Any]]:
        now = self._clock()
        row = await self._reader.worker(worker_id, now - timedelta(days=USAGE_DAYS))
        if row is None:
            return None
        allocations = await self._allocations.list_for(worker_id)
        inventory = self._inventory.installed_inventory(worker_id)
        installed = [{"model": name, "size_bytes": size} for name, size in sorted((inventory or {}).items())]
        active = [a for a in allocations if a.state == ACTIVE]
        pending = [a for a in allocations if a.state == PENDING_OWNER]
        operations = (await self._operations.operations(worker_id, OPERATION_LIMIT))[:OPERATION_LIMIT]
        agent = await self._agent(row)
        attempts = (
            [a.body() for a in (await self._updates.store.list_for(worker_id, UPDATE_LIMIT))][:UPDATE_LIMIT]
            if self._updates is not None
            else []
        )
        jobs = (await self._reader.worker_jobs(worker_id, JOB_LIMIT))[:JOB_LIMIT]
        measurements = sorted(
            await self._reader.benchmarks(None, worker_id), key=lambda m: str(m.get("at") or ""), reverse=True
        )[:MEASUREMENT_LIMIT]
        hardware = row.get("hardware") or {}
        return {
            "server_time": now.isoformat(),
            "worker": {
                "id": row["id"],
                "name": row["name"],
                "state": row["state"],
                "connected": self._inventory.is_connected(worker_id),
                "mode": row.get("mode"),
                "os": row.get("os"),
                "created_at": row.get("created_at"),
                "last_heartbeat_at": row.get("last_heartbeat_at"),
                "owner_user_id": row.get("owner_user_id"),
                "owner_email": row.get("owner_email"),
                "use_scope": use_scope(row),
                "hardware": hardware,
                "security": row.get("security") or {},
                "disk_free_bytes": _disk_free(hardware),
                "vram": vram_figures(worker_id, hardware, self._reserve_gb),
                "agent": agent,
                "pause": pause_summary(row, now),
                "safety_state": row.get("safety_state") or "ok",
                "safety_updated_at": row.get("safety_updated_at"),
                "active_jobs": row.get("active_jobs", 0),
                "capacity": row.get("capacity", 0),
            },
            "models": join_worker_models(
                installed, [{"model": a.model} for a in active], row.get("models") or []
            ),
            "installed_known": inventory is not None,
            "pending_allocations": [{"model": a.model, "requested_by": a.requested_by} for a in pending],
            # The runtime the Admin chose per allocated model; a model without an entry follows the Worker's preference.
            "allocation_runtimes": {a.model: a.runtime for a in active if getattr(a, "runtime", "")},
            "active_push": push_progress(await self._operations.active_push(worker_id)),
            "operations": [op.body() for op in operations],
            "update_attempts": attempts,
            "jobs": jobs,
            "measurements": measurements,
            "limits": {
                "operations": OPERATION_LIMIT,
                "update_attempts": UPDATE_LIMIT,
                "jobs": JOB_LIMIT,
                "measurements": MEASUREMENT_LIMIT,
            },
        }

    async def _agent(self, row: Mapping[str, Any]) -> dict[str, Any]:
        if self._updates is None:
            return {
                "agent_version": row.get("agent_version"),
                "update_state": row.get("update_state") or "current",
                "outdated": False,
                "manifest_version": None,
                "last_attempt": None,
                "auto_update_enabled": None,
            }
        summary = await self._updates.summary(row["id"], row.get("agent_version"))
        return {
            "agent_version": summary["agent_version"],
            "update_state": summary["update_state"],
            "outdated": summary["outdated"],
            "manifest_version": summary["manifest_version"],
            "last_attempt": summary["last_attempt"],
            "auto_update_enabled": self._updates.fleet_enabled,
        }


def build_router(service: WorkerDetailService, *, admin_dependency: Optional[Callable[..., Any]] = None) -> APIRouter:
    if admin_dependency is None:
        from server.auth.ip_allowlist import _default_admin_dependency  # noqa: PLC0415

        admin_dependency = _default_admin_dependency()
    router = APIRouter(tags=["pleiades"])

    @router.get("/pleiades/admin/workers/{worker_id}/detail")
    async def detail(worker_id: str, _actor: str = Depends(admin_dependency)) -> dict[str, Any]:
        body = await service.detail(worker_id)
        if body is None:
            raise HTTPException(
                ERROR_TABLE["worker_not_found"][0],
                detail={"code": "worker_not_found", "message": "No worker has this id."},
            )
        return body

    return router


__all__ = ["WorkerDetailService", "build_router", "OPERATION_LIMIT", "UPDATE_LIMIT", "JOB_LIMIT", "MEASUREMENT_LIMIT"]
