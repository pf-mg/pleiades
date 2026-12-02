import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
for name in list(sys.modules):
    if name == "app" or name.startswith("app."):
        sys.modules.pop(name, None)
sys.path.insert(0, str(ROOT / "pleiades-server"))

from app.database import Base, engine, SessionLocal
from app.models_orm import Application, ApiKey, CentralModelWhitelist, Job, Node, NodeModel
from app.orchestrator import jobs as job_module
from app.sanitizer import REDACTED


class FakeTransport:
    async def dispatch(self, node, job, payload, timeout_seconds):
        from app.orchestrator.transport.base import DispatchResult
        assert payload["messages"][0]["content"] == "hello"
        assert node.local_api_shared_secret == "secret"
        return DispatchResult(True, "success", response_text="world", raw_response={"ok": True}, duration_ms=7)


def setup_function():
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)


@pytest.mark.asyncio
async def test_dispatch_cycle_job_push_result(monkeypatch):
    monkeypatch.setattr(job_module, "HttpPushTransport", lambda: FakeTransport())
    db = SessionLocal()
    db.add(Application(application_id="app-1", name="demo", owner_id="o", system_id="s"))
    db.add(ApiKey(key_id="key-1", application_id="app-1", key_name="k", key_prefix="p", key_hash="h", scopes="chat:write"))
    db.add(CentralModelWhitelist(model_id="m1", model_name="qwen", display_name="Qwen", status="approved", is_enabled=True))
    db.add(Node(node_id="n1", node_name="node", local_api_url="http://node", local_api_shared_secret="secret", ollama_safe_to_use=True, last_heartbeat_at=datetime.now(timezone.utc)))
    db.add(NodeModel(node_id="n1", model_name="qwen", locally_shared=True))
    job = Job(job_id="job-1", application_id="app-1", api_key_id="key-1", owner_id="o", system_id="s", model="qwen", prompt=REDACTED)
    db.add(job)
    db.commit()
    row = await job_module.dispatch_job(db, job, "hello")
    assert row.status == "success"
    assert row.node_id == "n1"
    assert row.response == REDACTED
