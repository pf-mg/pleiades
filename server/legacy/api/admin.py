"""Admin routes for Workers. The remaining admin routes are mounted in app.main."""

import logging

from fastapi import APIRouter, Depends, Response
from sqlalchemy.orm import Session

from server.legacy.auth import AuthContext, require_admin
from server.legacy.database import get_db
from server.legacy.models_orm import Worker
from server.legacy.worker_compat import dual_worker_fields

logger = logging.getLogger("pleiades.server.admin")

router = APIRouter(tags=["admin"])


def workers_logic(db: Session) -> dict:
    return {"data": [{**dual_worker_fields(w.worker_id), "worker_name": w.worker_name, "node_name": w.worker_name, "local_api_url": w.local_api_url, "ollama_safe_to_use": w.ollama_safe_to_use, "vllm_safe_to_use": w.vllm_safe_to_use, "last_heartbeat_at": w.last_heartbeat_at} for w in db.query(Worker).all()]}


@router.get("/admin/workers")
def admin_workers(ctx: AuthContext = Depends(require_admin), db: Session = Depends(get_db)):
    return workers_logic(db)


@router.get("/admin/nodes", deprecated=True)
def admin_nodes(response: Response, ctx: AuthContext = Depends(require_admin), db: Session = Depends(get_db)):
    response.headers["Deprecation"] = "true"
    logger.warning("Legacy route /admin/nodes used; migrate to /admin/workers")
    return workers_logic(db)
