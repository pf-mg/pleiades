"""Legacy route equivalence and Rocket contract tests (worker-runtimes task 10.4).

Properties 4-7 of the worker-runtimes design. There is no property-testing
library in the project venv, so each property is checked over a seeded set of
generated inputs.

**Validates: Requirements 3.2, 3.3, 3.4, 3.5, 3.8, 3.9, 10.7**
"""

import random
import sys
from datetime import datetime, timezone
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[2]
for _name in list(sys.modules):
    if _name == "app" or _name.startswith("app."):
        sys.modules.pop(_name, None)
sys.path.insert(0, str(ROOT / "pleiades-server"))

from app.api_keys import create_api_key
from app.database import Base, SessionLocal, engine
from app.main import app
from app.models_orm import Application, CentralModelWhitelist, Job, Worker, WorkerModel
from app.orchestrator.transport.base import DispatchResult
from app.orchestrator.transport.http_push import HttpPushTransport
from app.worker_compat import dual_worker_fields, resolve_worker_id, resolve_worker_name

WORKER = {"Authorization": "Bearer demo-worker-token"}
ADMIN = {"Authorization": "Bearer demo-admin-key"}
APP_KEY = {"Authorization": "Bearer plain-app-key"}
RNG_SEED = 20240611


def reset_db(with_worker: bool = True) -> None:
    Base.metadata.drop_all(bind=engine)
    Base.metadata.create_all(bind=engine)
    db = SessionLocal()
    try:
        db.add(Application(application_id="app-1", name="demo", owner_id="o", system_id="s"))
        create_api_key(db, "app-1", plain_key="plain-app-key")
        db.add(CentralModelWhitelist(model_id="m1", model_name="qwen", display_name="Qwen", status="approved", is_enabled=True))
        if with_worker:
            db.add(Worker(worker_id="w1", worker_name="worker-one", local_api_url="http://worker.invalid", local_api_shared_secret="secret", ollama_safe_to_use=True, last_heartbeat_at=datetime.now(timezone.utc)))
            db.add(WorkerModel(worker_id="w1", model_name="qwen", runtime="ollama", locally_shared=True))
        db.commit()
    finally:
        db.close()


@pytest.fixture
def client():
    reset_db()
    return TestClient(app)


@pytest.fixture
def fake_dispatch(monkeypatch):
    """Replace only the network hop to the Worker's local API."""

    async def dispatch(self, worker, job, payload, timeout_seconds):
        return DispatchResult(True, "success", response_text="hello", raw_response={}, duration_ms=5)

    monkeypatch.setattr(HttpPushTransport, "dispatch", dispatch)


def make_job(job_id: str = "job-x") -> None:
    db = SessionLocal()
    try:
        db.add(Job(job_id=job_id, application_id="app-1", api_key_id="k", owner_id="o", system_id="s", model="qwen", status="running", node_id="w1"))
        db.commit()
    finally:
        db.close()


def register_body(rng: random.Random, key_style: str) -> dict:
    suffix = rng.randrange(10_000)
    body = {
        "local_api_url": f"http://127.0.0.1:{rng.randrange(1024, 60000)}",
        "local_models": [f"m{suffix}"],
        "locally_shared_models": [f"m{suffix}"],
        "ollama_security": {"safe_to_use": bool(rng.getrandbits(1))},
    }
    body[f"{key_style}_id"] = f"id-{suffix}"
    body[f"{key_style}_name"] = f"name-{suffix}"
    return body


def assert_deprecated(res) -> None:
    assert res.headers.get("Deprecation") == "true"


def assert_not_deprecated(res) -> None:
    assert "deprecation" not in {k.lower() for k in res.headers}


# --- Property 4: legacy route == new route + Deprecation header -------------


@pytest.mark.parametrize("key_style", ["worker", "node"])
def test_register_legacy_equals_new(key_style):
    rng = random.Random(RNG_SEED)
    for _ in range(10):
        body = register_body(rng, key_style)
        reset_db(with_worker=False)
        c = TestClient(app)
        new = c.post("/worker/register", headers=WORKER, json=body)
        reset_db(with_worker=False)
        c = TestClient(app)
        old = c.post("/register", headers=WORKER, json=body)
        assert new.status_code == old.status_code == 200
        # The shared secret is random; everything else must match.
        assert {k: v for k, v in new.json().items() if k != "local_api_shared_secret"} == {k: v for k, v in old.json().items() if k != "local_api_shared_secret"}
        assert_deprecated(old)
        assert_not_deprecated(new)


def test_heartbeat_legacy_equals_new(client):
    rng = random.Random(RNG_SEED)
    for _ in range(10):
        body = {"worker_id": "w1", "local_api_url": f"http://127.0.0.1:{rng.randrange(1024, 60000)}", "ollama_security": {"safe_to_use": True}}
        new = client.post("/worker/heartbeat", headers=WORKER, json=body)
        old = client.post("/heartbeat", headers=WORKER, json=body)
        assert new.status_code == old.status_code == 200
        assert new.json() == old.json()
        assert_deprecated(old)
        assert_not_deprecated(new)


def test_heartbeat_unknown_worker_same_error(client):
    body = {"worker_id": "ghost"}
    new = client.post("/worker/heartbeat", headers=WORKER, json=body)
    old = client.post("/heartbeat", headers=WORKER, json=body)
    assert new.status_code == old.status_code == 404
    assert new.json() == old.json()


@pytest.mark.parametrize("payload", [{"ok": True, "response": "done"}, {"ok": False, "response": ""}])
def test_job_result_legacy_equals_new(client, payload):
    make_job("job-new")
    make_job("job-old")
    new = client.post("/worker/jobs/job-new/result", headers=WORKER, json=payload)
    old = client.post("/jobs/job-old/result", headers=WORKER, json=payload)
    assert new.status_code == old.status_code == 200
    assert new.json() == old.json()
    assert_deprecated(old)
    assert_not_deprecated(new)


def test_job_result_unknown_job_same_error(client):
    new = client.post("/worker/jobs/nope/result", headers=WORKER, json={})
    old = client.post("/jobs/nope/result", headers=WORKER, json={})
    assert new.status_code == old.status_code == 404
    assert new.json() == old.json()


def test_server_model_policy_legacy_equals_new(client):
    new = client.get("/worker/server-model-policy", headers=WORKER)
    old = client.get("/node/server-model-policy", headers=WORKER)
    assert new.status_code == old.status_code == 200
    assert new.json() == old.json() == {"allowed_models": ["qwen"]}
    assert_deprecated(old)
    assert_not_deprecated(new)


@pytest.mark.parametrize("key_style", ["worker", "node"])
def test_console_key_legacy_equals_new(key_style):
    body = {f"{key_style}_id": "w1", f"{key_style}_name": "worker-one"}

    def call(path):
        reset_db()
        res = TestClient(app).post(path, headers=WORKER, json=body)
        assert res.status_code == 200
        data = res.json()
        # application_id, api_key_id, key_prefix and the key are random.
        return res, {"created": data["created"], "has_key": isinstance(data["api_key"], str), "keys": sorted(data)}

    new, new_shape = call("/worker/console-key")
    old, old_shape = call("/node/console-key")
    assert new_shape == old_shape
    assert_deprecated(old)
    assert_not_deprecated(new)


def test_console_key_missing_id_same_error(client):
    new = client.post("/worker/console-key", headers=WORKER, json={})
    old = client.post("/node/console-key", headers=WORKER, json={})
    assert new.status_code == old.status_code == 422
    assert new.json() == old.json()


def test_legacy_routes_keep_worker_auth(client):
    for path in ("/register", "/heartbeat"):
        assert client.post(path, json={}).status_code == 401
        assert client.post(path, headers=APP_KEY, json={}).status_code == 403


def test_legacy_route_logs_warning_naming_new_route(client, caplog):
    with caplog.at_level("WARNING", logger="pleiades.server.worker.legacy"):
        client.get("/node/server-model-policy", headers=WORKER)
    assert any("/worker/server-model-policy" in r.getMessage() for r in caplog.records)


# --- /admin/workers and /admin/nodes ----------------------------------------


def test_admin_nodes_equals_admin_workers(client):
    new = client.get("/admin/workers", headers=ADMIN)
    old = client.get("/admin/nodes", headers=ADMIN)
    assert new.status_code == old.status_code == 200
    assert new.json() == old.json()
    assert_deprecated(old)
    assert_not_deprecated(new)
    row = new.json()["data"][0]
    assert row["worker_id"] == row["node_id"] == "w1"
    assert row["worker_name"] == row["node_name"] == "worker-one"


def test_admin_workers_require_admin(client):
    for path in ("/admin/workers", "/admin/nodes"):
        assert client.get(path).status_code == 401
        assert client.get(path, headers=APP_KEY).status_code == 403


# --- Property 5: worker_* wins over node_* ----------------------------------


def test_resolve_priority_property():
    rng = random.Random(RNG_SEED)
    values = ["a", "b", "worker-1", "n-2", "x y"]
    for _ in range(100):
        body = {}
        w = rng.choice(values) if rng.getrandbits(1) else None
        n = rng.choice(values) if rng.getrandbits(1) else None
        if w is not None:
            body["worker_id"] = w
            body["worker_name"] = w + "-name"
        if n is not None:
            body["node_id"] = n
            body["node_name"] = n + "-name"
        expected_id = w if w is not None else n
        assert resolve_worker_id(body) == expected_id
        assert resolve_worker_name(body) == (expected_id + "-name" if expected_id is not None else None)


def test_register_prefers_worker_id_over_node_id(client):
    res = client.post("/worker/register", headers=WORKER, json={"worker_id": "new-id", "node_id": "old-id", "worker_name": "new-name", "node_name": "old-name"})
    assert res.status_code == 200
    assert res.json()["worker_id"] == res.json()["node_id"] == "new-id"
    db = SessionLocal()
    try:
        assert db.get(Worker, "new-id").worker_name == "new-name"
        assert db.get(Worker, "old-id") is None
    finally:
        db.close()


def test_register_accepts_only_legacy_fields(client):
    res = client.post("/register", headers=WORKER, json={"node_id": "legacy-id", "node_name": "legacy-name"})
    assert res.status_code == 200
    assert res.json()["worker_id"] == res.json()["node_id"] == "legacy-id"


# --- Property 6: dual fields -------------------------------------------------


def test_dual_worker_fields_property():
    rng = random.Random(RNG_SEED)
    for _ in range(50):
        wid = "".join(rng.choice("abcdef0123-") for _ in range(rng.randrange(1, 20)))
        assert dual_worker_fields(wid) == {"worker_id": wid, "node_id": wid}


def test_register_response_has_both_ids(client):
    for path in ("/worker/register", "/register"):
        data = client.post(path, headers=WORKER, json={"worker_id": "w9"}).json()
        assert data["worker_id"] == data["node_id"] == "w9"


def test_models_entry_has_both_counts(client):
    res = client.get("/models", headers=APP_KEY)
    assert res.status_code == 200
    entry = res.json()["data"][0]
    assert entry["active_safe_workers_count"] == entry["active_safe_nodes_count"] == 1


def test_v1_models_is_openai_format(client):
    res = client.get("/v1/models", headers=APP_KEY)
    assert res.status_code == 200
    body = res.json()
    assert body["object"] == "list"
    assert body["data"] and all(m["object"] == "model" and m["id"] for m in body["data"])
    assert client.get("/v1/models").status_code in (401, 403)


def test_chat_responses_have_both_ids(client, fake_dispatch):
    res = client.post("/chat", headers=APP_KEY, json={"model": "qwen", "prompt": "hi"})
    assert res.status_code == 200
    data = res.json()
    assert data["worker_id"] == data["node_id"] == "w1"

    res = client.post("/v1/chat/completions", headers=APP_KEY, json={"model": "qwen", "messages": [{"role": "user", "content": "hi"}]})
    assert res.status_code == 200
    pl = res.json()["pleiades"]
    assert pl["worker_id"] == pl["node_id"] == "w1"

    job_id = pl["job_id"]
    job = client.get(f"/jobs/{job_id}", headers=APP_KEY).json()
    assert job["worker_id"] == job["node_id"] == "w1"


# --- Property 7: Worker Token rejected on inference routes ------------------


@pytest.mark.parametrize(
    "method,path,body",
    [
        ("post", "/chat", {"model": "qwen", "prompt": "hi"}),
        ("post", "/v1/chat/completions", {"model": "qwen", "messages": []}),
        ("get", "/models", None),
        ("get", "/jobs", None),
    ],
)
def test_worker_token_rejected_on_inference_routes(client, method, path, body):
    kwargs = {"json": body} if body is not None else {}
    res = getattr(client, method)(path, headers=WORKER, **kwargs)
    assert res.status_code == 403
    detail = res.json()["detail"]
    assert detail["error"] == "invalid_credential_type"
    assert "Worker Token" in detail["message"]


# --- Rocket contract (docs/rocket-api-contract.md) ---------------------------


def test_health_contract(client):
    res = client.get("/health")
    assert res.status_code == 200
    assert res.json() == {"ok": True, "component": "pleiades-server", "version": "1.0.0"}


def test_models_contract(client):
    res = client.get("/models", headers=APP_KEY)
    assert res.status_code == 200
    body = res.json()
    assert set(body) == {"data"}
    entry = body["data"][0]
    assert set(entry) == {
        "model", "model_name", "display_name", "status",
        "active_safe_workers_count", "active_safe_nodes_count",
        "max_input_chars", "max_output_chars", "context_window_hint", "default_timeout_seconds",
    }
    assert entry["model"] == entry["model_name"] == "qwen"
    assert entry["display_name"] == "Qwen"
    assert entry["status"] == "approved"


def test_models_empty_without_active_worker():
    reset_db(with_worker=False)
    res = TestClient(app).get("/models", headers=APP_KEY)
    assert res.status_code == 200
    assert res.json() == {"data": []}


def test_models_errors_contract(client):
    res = client.get("/models")
    assert res.status_code == 401
    assert res.json() == {"detail": {"error": "unauthorized"}}


def test_chat_completions_contract(client, fake_dispatch):
    res = client.post("/v1/chat/completions", headers=APP_KEY, json={"model": "qwen", "messages": [{"role": "user", "content": "hi"}]})
    assert res.status_code == 200
    body = res.json()
    assert set(body) == {"id", "object", "created", "model", "choices", "usage", "pleiades"}
    assert body["object"] == "chat.completion"
    assert body["model"] == "qwen"
    # The requester always receives its answer; only the Server copy follows the store policy.
    assert body["choices"] == [{"index": 0, "message": {"role": "assistant", "content": "hello"}, "finish_reason": "stop"}]
    assert body["usage"] == {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0}
    assert set(body["pleiades"]) == {"job_id", "worker_id", "node_id", "duration_ms", "application_id", "redacted"}
    assert body["pleiades"]["job_id"] == body["id"]
    assert body["pleiades"]["application_id"] == "app-1"
    # Responses are hidden unless PLEIADES_DISPLAY_RESPONSES is set.
    assert body["pleiades"]["redacted"] is True


def test_chat_completions_async_and_stream(client, fake_dispatch):
    res = client.post("/v1/chat/completions", headers={**APP_KEY, "x-pleiades-async": "true"}, json={"model": "qwen", "messages": []})
    assert res.status_code == 200
    assert set(res.json()) == {"job_id", "status"}
    assert res.json()["status"] == "queued"

    res = client.post("/v1/chat/completions", headers=APP_KEY, json={"model": "qwen", "messages": [], "stream": True})
    assert res.status_code == 200
    assert res.headers["content-type"].startswith("text/event-stream")
    assert res.text.rstrip().endswith("data: [DONE]")
    assert res.text.count("chat.completion.chunk") == 2


def test_chat_completions_timeout_contract(client, monkeypatch):
    async def dispatch(self, worker, job, payload, timeout_seconds):
        return DispatchResult(False, "timed_out", error_type="dispatch_timeout")

    monkeypatch.setattr(HttpPushTransport, "dispatch", dispatch)
    res = client.post("/v1/chat/completions", headers=APP_KEY, json={"model": "qwen", "messages": []})
    assert res.status_code == 504
    assert res.json() == {"detail": {"error": "job_timed_out"}}


def test_old_routes_not_deprecated_for_rocket(client):
    assert_not_deprecated(client.get("/health"))
    assert_not_deprecated(client.get("/models", headers=APP_KEY))


def test_legacy_error_responses_keep_deprecation_header(client):
    # Auth errors, handler errors and validation errors all carry the header.
    res = client.post("/heartbeat", json={})
    assert res.status_code == 401
    assert_deprecated(res)
    res = client.post("/heartbeat", headers=WORKER, json={"worker_id": "ghost"})
    assert res.status_code == 404
    assert_deprecated(res)
    res = client.post("/heartbeat", headers=WORKER, content="[1]")
    assert res.status_code == 422
    assert_deprecated(res)
    # The new routes stay clean on errors.
    assert_not_deprecated(client.post("/worker/heartbeat", headers=WORKER, json={"worker_id": "ghost"}))

