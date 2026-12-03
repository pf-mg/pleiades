import sys
from pathlib import Path
from datetime import datetime, timezone
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[2]
for name in list(sys.modules):
    if name == "app" or name.startswith("app."):
        sys.modules.pop(name, None)
sys.path.insert(0, str(ROOT / "pleiades-server"))

from app.api_keys import create_api_key
from app.database import Base, engine, SessionLocal
from app.main import app
from app.models_orm import Application, CentralModelWhitelist, Node, NodeModel


def setup_function():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    db.add(Application(application_id="app-1", name="demo", owner_id="o", system_id="s"))
    create_api_key(db, "app-1", plain_key="plain-app-key")
    db.add(CentralModelWhitelist(model_id="m1", model_name="qwen", display_name="Qwen", status="approved", is_enabled=True))
    db.add(Node(node_id="n1", node_name="node", local_api_url="http://node", local_api_shared_secret="secret", ollama_safe_to_use=True, last_heartbeat_at=datetime.now(timezone.utc)))
    db.add(NodeModel(node_id="n1", model_name="qwen", locally_shared=True))
    db.commit()


def test_node_token_rejected_in_chat():
    client = TestClient(app)
    res = client.post("/chat", headers={"Authorization": "Bearer demo-worker-token"}, json={"model": "qwen", "prompt": "hi"})
    assert res.status_code == 403
    assert res.json()["detail"]["error"] == "invalid_credential_type"


def test_admin_accepted_in_admin_endpoint():
    client = TestClient(app)
    res = client.get("/admin/models/whitelist", headers={"Authorization": "Bearer demo-admin-key"})
    assert res.status_code == 200


def test_application_key_accepted_for_models():
    client = TestClient(app)
    res = client.get("/models", headers={"Authorization": "Bearer plain-app-key"})
    assert res.status_code == 200
    assert res.json()["data"][0]["model"] == "qwen"
