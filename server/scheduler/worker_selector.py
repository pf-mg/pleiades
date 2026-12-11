from sqlalchemy.orm import Session
from server.governance.model_governance import runtime_safe, worker_state
from server.legacy.models_orm import Worker, WorkerModel


def select_worker(db: Session, model_name: str) -> Worker | None:
    candidates = []
    for wm in db.query(WorkerModel).filter(WorkerModel.model_name == model_name, WorkerModel.locally_shared.is_(True)).all():
        worker = db.get(Worker, wm.worker_id)
        if worker and worker_state(worker) == "active" and runtime_safe(worker, wm.runtime) and worker.local_api_url:
            if worker not in candidates:
                candidates.append(worker)
    return sorted(candidates, key=lambda w: w.last_heartbeat_at)[-1] if candidates else None


# Transition alias for the pre-rename name.
select_node = select_worker
