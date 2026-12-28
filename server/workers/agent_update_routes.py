"""Admin routes of the Worker_Agent auto-update (spec worker-model-push-and-panel, Requirements 11.12 and 11.13).

* ``GET /pleiades/admin/agent-update``: the Bundle_Manifest version, the fleet Auto_Update setting and, for every
  worker that is not revoked, its Agent_Version, Update_State, ``outdated`` flag and last update attempt.
* ``GET /pleiades/admin/workers/{worker_id}/agent-update``: the same fields for one worker (404 ``worker_not_found``).

Both use the admin dependency and are mounted on the admin router only, so the worker listener answers 404. The
Cluster and Worker_Detail data can merge the same fields with ``AgentUpdateService.summaries`` and ``summary``.
"""

from __future__ import annotations

from typing import Any, Callable, Optional

from fastapi import APIRouter, Depends, HTTPException

from server.errors import ERROR_TABLE
from server.workers.agent_update import AgentUpdateService

ROUTE_PREFIX = "/pleiades/admin"
FLEET_PATH = f"{ROUTE_PREFIX}/agent-update"
WORKER_PATH = f"{ROUTE_PREFIX}/workers/{{worker_id}}/agent-update"


def build_router(service: AgentUpdateService, *, admin_dependency: Optional[Callable[..., Any]] = None) -> APIRouter:
    if admin_dependency is None:
        from server.auth.ip_allowlist import _default_admin_dependency  # noqa: PLC0415

        admin_dependency = _default_admin_dependency()
    router = APIRouter(tags=["pleiades"])

    @router.get(FLEET_PATH)
    async def fleet(_actor: str = Depends(admin_dependency)) -> dict[str, Any]:
        workers = await service.summaries()
        return {
            "manifest_version": service.manifest_version(),
            "auto_update_enabled": service.fleet_enabled,
            "workers": [workers[wid] for wid in sorted(workers)],
        }

    @router.get(WORKER_PATH)
    async def one(worker_id: str, _actor: str = Depends(admin_dependency)) -> dict[str, Any]:
        versions = await service.store.worker_versions()
        if worker_id not in versions:
            raise HTTPException(
                ERROR_TABLE["worker_not_found"][0],
                detail={"code": "worker_not_found", "message": "No worker has this id."},
            )
        body = await service.summary(worker_id, versions[worker_id])
        body["auto_update_enabled"] = service.fleet_enabled
        body["attempts"] = [a.body() for a in await service.store.list_for(worker_id, 10)]
        return body

    return router


__all__ = ["build_router", "FLEET_PATH", "WORKER_PATH"]
