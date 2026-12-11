from datetime import timedelta
from sqlalchemy.orm import Session
from server.legacy.config import get_settings
from server.legacy.models_orm import CentralModelWhitelist, Worker, WorkerModel, as_aware_utc, now


ALLOWED_STATUS = {"approved", "testing"}


def worker_state(worker: Worker) -> str:
    if not worker.last_heartbeat_at:
        return "inactive"
    age = now() - as_aware_utc(worker.last_heartbeat_at)
    settings = get_settings()
    if age < timedelta(seconds=settings.worker_timeout_seconds):
        return "active"
    if age < timedelta(seconds=settings.worker_hard_timeout_seconds):
        return "stale"
    return "inactive"


def runtime_safe(worker: Worker, runtime: str | None) -> bool:
    """True when the worker's security report for `runtime` has safe_to_use=true."""
    rt = (runtime or "ollama").lower()
    if rt == "ollama":
        return bool(worker.ollama_safe_to_use)
    if rt == "vllm":
        return bool(worker.vllm_safe_to_use)
    return False


def central_allowed(db: Session, model_name: str) -> CentralModelWhitelist | None:
    row = db.query(CentralModelWhitelist).filter(CentralModelWhitelist.model_name == model_name).first()
    if row and row.is_enabled and row.status in ALLOWED_STATUS:
        return row
    return None


def available_models(db: Session) -> list[dict]:
    rows = []
    for cm in db.query(CentralModelWhitelist).filter(CentralModelWhitelist.is_enabled.is_(True)).all():
        if cm.status not in ALLOWED_STATUS:
            continue
        count = 0
        for wm in db.query(WorkerModel).filter(WorkerModel.model_name == cm.model_name, WorkerModel.locally_shared.is_(True)).all():
            worker = db.get(Worker, wm.worker_id)
            if worker and worker_state(worker) == "active" and runtime_safe(worker, wm.runtime):
                count += 1
        if count:
            rows.append({
                "model": cm.model_name,
                "model_name": cm.model_name,
                "display_name": cm.display_name,
                "status": cm.status,
                "active_safe_workers_count": count,
                "active_safe_nodes_count": count,  # legacy alias (transition period)
                "max_input_chars": cm.max_input_chars,
                "max_output_chars": cm.max_output_chars,
                "context_window_hint": cm.context_window_hint,
                "default_timeout_seconds": cm.default_timeout_seconds,
            })
    return rows


def detected_models(db: Session) -> list[dict]:
    from server.workers.worker import runtime_preference  # local import: api.worker imports this module

    order = runtime_preference()
    names = sorted({m.model_name for m in db.query(WorkerModel).all()})
    out = []
    for name in names:
        wms = db.query(WorkerModel).filter(WorkerModel.model_name == name).all()
        shared = any(m.locally_shared for m in wms)
        approved = central_allowed(db, name) is not None
        active_safe = 0
        for m in wms:
            worker = db.get(Worker, m.worker_id)
            if worker and worker_state(worker) == "active" and runtime_safe(worker, m.runtime) and m.locally_shared:
                active_safe += 1
        runtimes = sorted({m.runtime or "ollama" for m in wms}, key=lambda rt: order.index(rt) if rt in order else len(order))
        out.append({
            "model_name": name,
            "runtime": runtimes[0],
            "runtimes": runtimes,
            "workers_count": len({m.worker_id for m in wms}),
            "nodes_count": len({m.worker_id for m in wms}),  # legacy alias (transition period)
            "active_safe_workers_count": active_safe,
            "active_safe_nodes_count": active_safe,  # legacy alias (transition period)
            "locally_shared": shared,
            "centrally_approved": approved,
            "available_for_inference": approved and active_safe > 0,
        })
    return out


# Transition alias for the pre-rename name.
node_state = worker_state
