"""Worker-facing routes (``/worker/*``).

The route handlers are thin wrappers around the ``*_logic`` functions below.
The legacy routes (``/register``, ``/heartbeat`` ...) reuse the same functions
during the Transition_Period.
"""

import json
import logging
import os
import secrets
from uuid import uuid4

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy.orm import Session

from server.legacy.api_keys import create_api_key, revoke_key
from server.legacy.auth import AuthContext, require_worker
from server.legacy.config import get_settings
from server.legacy.database import get_db
from server.governance.model_governance import available_models
from server.legacy.models_orm import ApiKey, Application, CentralModelWhitelist, Job, Worker, WorkerModel, now
from server.privacy.sanitizer import redact_if_disabled
from server.legacy.schemas import WorkerHeartbeatRequest, WorkerRegisterRequest
from server.legacy.worker_compat import dual_worker_fields, resolve_worker_id, resolve_worker_name
from server.legacy.worker_console import WORKER_CONSOLE_TYPE

logger = logging.getLogger("pleiades.server.worker")

router = APIRouter(prefix="/worker", tags=["worker"])

SUPPORTED_RUNTIMES = ("ollama", "vllm")
DEFAULT_RUNTIME_PREFERENCE = "ollama,vllm"


def runtime_preference() -> list[str]:
    """Runtime precedence for the aggregated model view (``PLEIADES_WORKER_RUNTIME_PREFERENCE``)."""
    raw = os.environ.get("PLEIADES_WORKER_RUNTIME_PREFERENCE") or DEFAULT_RUNTIME_PREFERENCE
    order = [p.strip().lower() for p in raw.split(",") if p.strip().lower() in SUPPORTED_RUNTIMES]
    for rt in SUPPORTED_RUNTIMES:
        if rt not in order:
            order.append(rt)
    return order


def _security_reports(req: WorkerRegisterRequest | WorkerHeartbeatRequest) -> tuple[dict, dict | None]:
    """Return (ollama_report, vllm_report). ``vllm_report`` is None when not sent."""
    ollama: dict = {}
    vllm: dict | None = None
    if req.security is not None:
        if req.security.ollama is not None:
            ollama = req.security.ollama.model_dump()
        if req.security.vllm is not None:
            vllm = req.security.vllm.model_dump()
    if not ollama and req.ollama_security:
        ollama = dict(req.ollama_security)
    return ollama, vllm


def _apply_security(worker: Worker, req: WorkerRegisterRequest | WorkerHeartbeatRequest) -> None:
    ollama, vllm = _security_reports(req)
    worker.ollama_safe_to_use = bool(ollama.get("safe_to_use", False))
    worker.ollama_security_json = json.dumps(ollama)
    if vllm is not None:
        worker.vllm_safe_to_use = bool(vllm.get("safe_to_use", False))
        worker.vllm_security_json = json.dumps(vllm)
    else:
        worker.vllm_safe_to_use = False
        worker.vllm_security_json = "{}"


def _announced_models(req: WorkerRegisterRequest | WorkerHeartbeatRequest) -> tuple[list[tuple[str, str]], str | None] | None:
    """Return ``(pairs, scope)`` or None when the body carries no model list.

    ``scope`` is None when ``models`` was sent (full replacement) and ``"ollama"``
    when only the legacy ``local_models`` was sent (replaces the ollama set only).
    An empty list is different from an absent field.
    """
    if req.models is not None:
        pairs = [(m.name, (m.runtime or "ollama").lower()) for m in req.models]
        scope = None
    elif "local_models" in req.model_fields_set:
        pairs = [(name, "ollama") for name in req.local_models]
        scope = "ollama"
    else:
        return None
    for _, runtime in pairs:
        if runtime not in SUPPORTED_RUNTIMES:
            raise HTTPException(422, detail={"error": "invalid_runtime", "message": "Accepted runtimes: " + ", ".join(SUPPORTED_RUNTIMES)})
    return list(dict.fromkeys(pairs)), scope


def sync_worker_models(db: Session, worker: Worker, req: WorkerRegisterRequest | WorkerHeartbeatRequest) -> None:
    """Make the stored (model, runtime) set of ``worker`` match what it announced.

    Upserts and removals happen in the caller's transaction (no commit here).
    Only rows of ``worker`` are touched.
    """
    announced = _announced_models(req)
    if announced is None:
        return
    pairs, scope = announced
    wanted = set(pairs)
    shared = set(req.locally_shared_models)
    existing = db.query(WorkerModel).filter(WorkerModel.worker_id == worker.worker_id).all()
    by_key = {(wm.model_name, wm.runtime): wm for wm in existing}
    for key, wm in by_key.items():
        if key not in wanted and (scope is None or wm.runtime == scope):
            db.delete(wm)
    for name, runtime in pairs:
        wm = by_key.get((name, runtime))
        if wm is None:
            wm = WorkerModel(worker_id=worker.worker_id, model_name=name, runtime=runtime)
            db.add(wm)
        wm.locally_available = True
        wm.locally_shared = name in shared
        # Same whitelist rule for every runtime.
        wm.centrally_allowed = db.query(CentralModelWhitelist).filter(
            CentralModelWhitelist.model_name == name, CentralModelWhitelist.is_enabled.is_(True)
        ).first() is not None
        wm.last_seen_at = now()


def register_logic(db: Session, payload: dict) -> dict:
    req = WorkerRegisterRequest.model_validate(payload)
    worker_id = resolve_worker_id(payload) or f"worker-{uuid4().hex[:8]}"
    existing = db.get(Worker, worker_id)
    worker = existing or Worker(worker_id=worker_id, worker_name=resolve_worker_name(payload) or worker_id)
    if not worker.local_api_shared_secret:
        worker.local_api_shared_secret = secrets.token_urlsafe(32)
    worker.worker_name = resolve_worker_name(payload) or worker.worker_name
    worker.local_api_url = req.local_api_url if req.local_api_url is not None else worker.local_api_url
    worker.last_heartbeat_at = now()
    _apply_security(worker, req)
    if not existing:
        db.add(worker)
        db.flush()
    try:
        sync_worker_models(db, worker, req)
        db.commit()
    except Exception:
        db.rollback()
        raise
    return {**dual_worker_fields(worker.worker_id), "local_api_shared_secret": worker.local_api_shared_secret}


def heartbeat_logic(db: Session, payload: dict) -> dict:
    req = WorkerHeartbeatRequest.model_validate(payload)
    worker = db.get(Worker, resolve_worker_id(payload) or "")
    if not worker:
        raise HTTPException(404, detail={"error": "worker_not_registered"})
    worker.last_heartbeat_at = now()
    worker.local_api_url = req.local_api_url if req.local_api_url is not None else worker.local_api_url
    _apply_security(worker, req)
    try:
        sync_worker_models(db, worker, req)
        db.commit()
    except Exception:
        db.rollback()
        raise
    return {"ok": True, "server_allowed_models": [m["model"] for m in available_models(db)]}


def job_result_logic(db: Session, job_id: str, payload: dict) -> dict:
    row = db.get(Job, job_id)
    if not row:
        raise HTTPException(404, detail={"error": "not_found"})
    if row.status == "timed_out":
        return {"ok": True, "late_result_discarded": True}
    settings = get_settings()
    row.status = "success" if payload.get("ok", True) else "failed"
    row.response = redact_if_disabled(payload.get("response", ""), settings.store_responses)
    row.output_size_chars = len(payload.get("response", ""))
    row.finished_at = now()
    db.commit()
    return {"ok": True}


def server_policy_logic(db: Session) -> dict:
    return {"allowed_models": [m["model"] for m in available_models(db)]}


def console_key_logic(db: Session, payload: dict) -> dict:
    settings = get_settings()
    worker_id = resolve_worker_id(payload)
    if not worker_id:
        raise HTTPException(422, detail={"error": "worker_id_required"})
    worker_name = resolve_worker_name(payload) or worker_id
    name = f"{settings.worker_console_app_prefix}-{worker_name}"
    app_row = db.query(Application).filter(Application.name == name).first()
    if not app_row:
        app_row = Application(
            application_id=f"app-{uuid4().hex[:12]}",
            name=name,
            description=f"Local Prompt Console of Worker {worker_id}.",
            owner_id="local",
            system_id="pleiades-worker-console",
            linked_node_id=worker_id,
            application_type=WORKER_CONSOLE_TYPE,
            requests_per_minute=30,
            max_concurrent_jobs=1,
            max_payload_size_mb=5,
        )
        db.add(app_row)
        db.commit()
    active_key = db.query(ApiKey).filter(
        ApiKey.application_id == app_row.application_id, ApiKey.status == "active", ApiKey.is_auto_generated.is_(True)
    ).first()
    if active_key and not payload.get("regenerate"):
        return {"application_id": app_row.application_id, "api_key_id": active_key.key_id, "key_prefix": active_key.key_prefix, "api_key": None, "created": False}
    if active_key:
        revoke_key(db, active_key.key_id, "worker")
    key_row, plain = create_api_key(db, app_row.application_id, "worker-console", is_auto_generated=True)
    return {"application_id": app_row.application_id, "api_key_id": key_row.key_id, "key_prefix": key_row.key_prefix, "api_key": plain, "created": True}


def aggregated_models_logic(db: Session, worker_id: str | None = None) -> list[dict]:
    """One entry per model name; runtime picked by ``PLEIADES_WORKER_RUNTIME_PREFERENCE``."""
    order = runtime_preference()
    q = db.query(WorkerModel)
    if worker_id:
        q = q.filter(WorkerModel.worker_id == worker_id)
    by_name: dict[str, list[WorkerModel]] = {}
    for wm in q.all():
        by_name.setdefault(wm.model_name, []).append(wm)
    out = []
    for name in sorted(by_name):
        rows = by_name[name]
        runtimes = sorted({r.runtime for r in rows}, key=lambda rt: order.index(rt) if rt in order else len(order))
        out.append({"model_name": name, "runtime": runtimes[0], "runtimes": runtimes})
    return out


@router.post("/register")
def register(payload: dict, ctx: AuthContext = Depends(require_worker), db: Session = Depends(get_db)):
    return register_logic(db, payload)


@router.post("/heartbeat")
def heartbeat(payload: dict, ctx: AuthContext = Depends(require_worker), db: Session = Depends(get_db)):
    return heartbeat_logic(db, payload)


@router.post("/jobs/{job_id}/result")
def job_result(job_id: str, payload: dict, ctx: AuthContext = Depends(require_worker), db: Session = Depends(get_db)):
    return job_result_logic(db, job_id, payload)


@router.get("/server-model-policy")
def server_policy(ctx: AuthContext = Depends(require_worker), db: Session = Depends(get_db)):
    return server_policy_logic(db)


@router.post("/console-key")
def console_key(payload: dict, ctx: AuthContext = Depends(require_worker), db: Session = Depends(get_db)):
    return console_key_logic(db, payload)


@router.get("/models")
def worker_models(worker_id: str | None = None, ctx: AuthContext = Depends(require_worker), db: Session = Depends(get_db)):
    return {"data": aggregated_models_logic(db, worker_id)}
