from sqlalchemy.orm import Session
from ..model_governance import node_state
from ..models_orm import Node, NodeModel


def select_node(db: Session, model_name: str) -> Node | None:
    candidates = []
    for nm in db.query(NodeModel).filter(NodeModel.model_name == model_name, NodeModel.locally_shared.is_(True)).all():
        node = db.get(Node, nm.node_id)
        if node and node_state(node) == "active" and node.ollama_safe_to_use and node.local_api_url:
            candidates.append(node)
    return sorted(candidates, key=lambda n: n.last_heartbeat_at)[-1] if candidates else None
