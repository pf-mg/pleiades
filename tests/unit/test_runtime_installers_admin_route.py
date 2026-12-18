import json
from fastapi import FastAPI
from fastapi.testclient import TestClient
from server.workers.install import build_router
from server.workers.runtime_installers import CheckState
def mk(tmp, env):
    app = FastAPI(); r = build_router(tls_dir=tmp, admin_dependency=lambda: "a", env={"PLEIADES_RUNTIME_INSTALLERS_DIR": str(tmp), **env})
    app.include_router(r); return TestClient(app), r
def test_unknown(tmp_path):
    c, _ = mk(tmp_path, {})
    assert c.get("/pleiades/admin/workers/runtime-installers").json() == {"ollama": {"tag": None, "size": None, "published_at": None, "fetched_at": None, "last_check_at": None, "last_result": None, "last_cause": None, "check_enabled": True}}
def test_state_and_disabled(tmp_path):
    c, r = mk(tmp_path, {"PLEIADES_OLLAMA_RELEASE_CHECK": "false"})
    r.runtime_store.record(CheckState(last_check_at="2024-01-01T00:00:00Z", result="failed", tag=None, cause="network"))
    o = c.get("/pleiades/admin/workers/runtime-installers").json()["ollama"]
    assert o["last_result"] == "failed" and o["last_cause"] == "network" and o["check_enabled"] is False and o["tag"] is None
