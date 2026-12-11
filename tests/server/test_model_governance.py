from datetime import datetime, timezone
from server.legacy.database import Base, engine, SessionLocal
from server.governance.model_governance import available_models
from server.legacy.models_orm import CentralModelWhitelist, Node, NodeModel


def setup_function():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)


def test_dual_whitelist_available_only_with_active_safe_node():
    db = SessionLocal()
    db.add(CentralModelWhitelist(model_id="m1", model_name="qwen", display_name="Qwen", status="approved", is_enabled=True))
    db.add(CentralModelWhitelist(model_id="m2", model_name="mistral", display_name="Mistral", status="blocked", is_enabled=True))
    db.add(Node(node_id="n1", node_name="node", local_api_url="http://127.0.0.1:7842", ollama_safe_to_use=True, last_heartbeat_at=datetime.now(timezone.utc)))
    db.add(NodeModel(node_id="n1", model_name="qwen", locally_shared=True))
    db.add(NodeModel(node_id="n1", model_name="mistral", locally_shared=True))
    db.commit()
    models = available_models(db)
    assert [m["model"] for m in models] == ["qwen"]


def test_approved_without_node_is_unavailable():
    db = SessionLocal()
    db.add(CentralModelWhitelist(model_id="m1", model_name="qwen", display_name="Qwen", status="approved", is_enabled=True))
    db.commit()
    assert available_models(db) == []
