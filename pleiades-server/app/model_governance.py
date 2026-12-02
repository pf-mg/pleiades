from datetime import timedelta
from sqlalchemy.orm import Session
from .config import get_settings
from .models_orm import CentralModelWhitelist, Node, NodeModel, as_aware_utc, now


ALLOWED_STATUS = {"approved", "testing"}


def node_state(node: Node) -> str:
    if not node.last_heartbeat_at:
        return "inactive"
    age = now() - as_aware_utc(node.last_heartbeat_at)
    settings = get_settings()
    if age < timedelta(seconds=settings.node_timeout_seconds):
        return "active"
    if age < timedelta(seconds=settings.node_hard_timeout_seconds):
        return "stale"
    return "inactive"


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
        for nm in db.query(NodeModel).filter(NodeModel.model_name == cm.model_name, NodeModel.locally_shared.is_(True)).all():
            node = db.get(Node, nm.node_id)
            if node and node_state(node) == "active" and node.ollama_safe_to_use:
                count += 1
        if count:
            rows.append({
                "model": cm.model_name,
                "model_name": cm.model_name,
                "display_name": cm.display_name,
                "status": cm.status,
                "active_safe_nodes_count": count,
                "max_input_chars": cm.max_input_chars,
                "max_output_chars": cm.max_output_chars,
                "context_window_hint": cm.context_window_hint,
                "default_timeout_seconds": cm.default_timeout_seconds,
            })
    return rows


def detected_models(db: Session) -> list[dict]:
    names = sorted({m.model_name for m in db.query(NodeModel).all()})
    out = []
    for name in names:
        nms = db.query(NodeModel).filter(NodeModel.model_name == name).all()
        shared = any(m.locally_shared for m in nms)
        approved = central_allowed(db, name) is not None
        active_safe = 0
        for m in nms:
            node = db.get(Node, m.node_id)
            if node and node_state(node) == "active" and node.ollama_safe_to_use and m.locally_shared:
                active_safe += 1
        out.append({
            "model_name": name,
            "nodes_count": len({m.node_id for m in nms}),
            "active_safe_nodes_count": active_safe,
            "locally_shared": shared,
            "centrally_approved": approved,
            "available_for_inference": approved and active_safe > 0,
        })
    return out
