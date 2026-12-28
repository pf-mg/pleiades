"""The admin routes of the model push: preflight, push, cancel and removal (spec worker-model-push-and-panel,
Requirements 2.1-2.3, 5.1, 5.9, 7.3, 22.4, 22.5).

The routes run on a FastAPI app with the real error handlers and a ``ModelPushService`` on in-memory stores. The
worker-listener checks use the real ``PortRoutingMiddleware``.
"""
from __future__ import annotations

import json
import logging

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from test_model_push_service import ADMIN, Env, reader, run

from server.admin.error_codes import ERROR_CODES
from server.app import ADMIN as ADMIN_CLASS
from server.app import WORKER_FILE_PATHS, WORKER_FILE_PREFIX, WORKER_PREFIX, PortRoutingMiddleware, route_class
from server.errors import ERROR_TABLE, install_error_handlers
from server.workers import protocol as proto
from server.workers.model_push_routes import build_router
from server.workers.model_registry import RegistryConfigError, RegistrySettings

GIB = 1024**3
PORTS = {4000: "client", 4001: "worker", 4002: "admin"}
PUSH_ROUTES = [
    ("POST", "/pleiades/admin/workers/w1/model-push/preflight"),
    ("POST", "/pleiades/admin/workers/w1/model-push"),
    ("POST", "/pleiades/admin/workers/w1/model-push/1/cancel"),
    ("DELETE", "/pleiades/admin/workers/w1/models/qwen3:8b"),
    ("DELETE", "/pleiades/admin/workers/w1/models/library/qwen3:8b"),
    ("GET", "/pleiades/admin/model-lookup"),
    ("GET", "/pleiades/admin/curated-models"),
]
BODY = {"model": "qwen3:8b"}


def make(env: Env, *, admin=lambda: ADMIN, port: int = 4002) -> TestClient:
    app = FastAPI()
    app.include_router(build_router(env.service._registry, curated=lambda: ["a:1"], admin_dependency=admin, service=env.service))
    install_error_handlers(app)
    app.add_middleware(PortRoutingMiddleware, port_to_listener=PORTS)
    return TestClient(app, base_url=f"http://testserver:{port}")


@pytest.fixture()
def env() -> Env:
    return Env()


# --- behavior ---------------------------------------------------------------------------------


def test_preflight_answers_the_figures_and_sends_nothing(env):
    response = make(env).post("/pleiades/admin/workers/w1/model-push/preflight", json=BODY)
    assert response.status_code == 200
    body = response.json()
    assert body["verdict"] == "accepted" and body["fit_status"] == "fits" and body["vram"]["source"] == "registry"
    assert body["download_bytes"] > 0 and body["storage_reserve_bytes"] == 10 * GIB and body["disk_free_bytes"] == 200 * GIB
    assert env.transport.sent == [] and run(env.ops.list_for("w1")) == []


def test_a_refused_preflight_is_still_an_answer_with_the_code(env):
    env.workers.add(hardware={"gpus": [], "disk_free_bytes": 12 * GIB})
    body = make(env).post("/pleiades/admin/workers/w1/model-push/preflight", json=BODY).json()
    assert body["verdict"] == "refused" and body["code"] == "insufficient_disk"


def test_push_starts_an_operation_and_cancel_ends_it(env):
    client = make(env)
    started = client.post("/pleiades/admin/workers/w1/model-push", json=BODY)
    assert started.status_code == 200
    operation = started.json()["operation"]
    assert started.json()["status"] == "started" and operation["state"] == "requested" and operation["requested_by"] == ADMIN
    assert env.transport.sent == [("push", "w1", "qwen3:8b", None)]
    cancelled = client.post(f"/pleiades/admin/workers/w1/model-push/{operation['id']}/cancel")
    assert cancelled.status_code == 200 and cancelled.json()["operation"]["state"] == "cancelled"
    assert client.post("/pleiades/admin/workers/w1/model-push/999/cancel").json()["error"] == "operation_not_found"


def test_an_installed_model_answers_already_installed(env):
    env.transport.installed = frozenset({"qwen3:8b"})
    body = make(env).post("/pleiades/admin/workers/w1/model-push", json=BODY).json()
    assert body == {"status": "already_installed", "operation": None}


@pytest.mark.parametrize(
    ("arrange", "status", "code"),
    [
        (lambda e: e.workers.add(hardware={"gpus": [{"name": "g", "vram_total_gb": 2, "vram_free_gb": 2}], "disk_free_bytes": 99 * GIB}), 409, "override_required"),
        (lambda e: e.workers.add(hardware={"gpus": [{"name": "g", "vram_total_gb": 24, "vram_free_gb": 24}], "disk_free_bytes": 12 * GIB}), 409, "insufficient_disk"),
        (lambda e: e.workers.add(hardware={"gpus": [{"name": "g", "vram_total_gb": 24, "vram_free_gb": 24}]}), 409, "disk_unknown"),
        (lambda e: e.transport.connected.clear(), 409, "worker_offline"),
        (lambda e: e.workers.add(state="revoked"), 409, "worker_revoked"),
        (lambda e: setattr(e.transport, "runtimes", frozenset({"vllm"})), 409, "runtime_not_supported"),
        (lambda e: e.workers.add(capabilities=frozenset()), 409, "agent_too_old"),
        (lambda e: e.workers.add(security={"runtimes": {"ollama": {"ok": False}}}), 409, "runtime_not_safe"),
        (lambda e: e.block("qwen3:8b"), 409, "model_not_allowed"),
    ],
)
def test_a_refused_push_answers_the_error_code_as_the_error_field(env, arrange, status, code):
    arrange(env)
    response = make(env).post("/pleiades/admin/workers/w1/model-push", json=BODY)
    assert response.status_code == status and response.json()["error"] == code
    assert response.json()["message"] and code in ERROR_TABLE
    assert env.transport.sent == []


def test_other_error_codes_and_their_statuses(env):
    client = make(env)
    assert client.post("/pleiades/admin/workers/none/model-push", json=BODY).status_code == 404
    assert client.post("/pleiades/admin/workers/none/model-push", json=BODY).json()["error"] == "worker_not_found"
    bad = client.post("/pleiades/admin/workers/w1/model-push", json={"model": "Bad Name"})
    assert bad.status_code == 400 and bad.json()["error"] == "invalid_model_reference"
    cloud = client.post("/pleiades/admin/workers/w1/model-push", json={"model": "x:cloud", "override": ["too_large"]})
    assert cloud.json()["error"] == "cloud_model"
    assert client.post("/pleiades/admin/workers/w1/model-push", json=BODY).status_code == 200
    busy = client.post("/pleiades/admin/workers/w1/model-push", json={"model": "llama3.2:3b"})
    assert busy.status_code == 409 and busy.json()["error"] == "push_in_progress"
    assert busy.json()["details"]["model"] == "qwen3:8b"


def test_an_override_confirms_the_warning_and_the_error_lists_what_is_missing(env):
    env.workers.add(hardware={"gpus": [{"name": "g", "vram_total_gb": 2, "vram_free_gb": 2}], "disk_free_bytes": 99 * GIB})
    client = make(env)
    asked = client.post("/pleiades/admin/workers/w1/model-push", json=BODY)
    assert asked.json()["details"]["warnings"] == ["too_large"]
    sent = client.post("/pleiades/admin/workers/w1/model-push", json={**BODY, "override": ["too_large"]})
    assert sent.status_code == 200 and sent.json()["operation"]["override"] is True
    assert sent.json()["operation"]["warnings"] == ["too_large"]


@pytest.mark.parametrize("path", ["/pleiades/admin/workers/w1/models/qwen3:8b", "/pleiades/admin/workers/w1/models/library/qwen3:8b"])
def test_removal_takes_a_reference_with_slash_and_colon_in_the_path(env, path):
    env.transport.installed = frozenset({"qwen3:8b"})
    response = make(env).delete(path)
    assert response.status_code == 200 and response.json()["status"] == "started"
    assert env.transport.sent == [("remove", "w1", path.split("/models/")[1])]


def test_removal_answers_already_absent_and_the_refusal_codes(env):
    client = make(env)
    env.transport.installed = frozenset()
    assert client.delete("/pleiades/admin/workers/w1/models/qwen3:8b").json()["status"] == "already_absent"
    assert client.delete("/pleiades/admin/workers/w1/models/Bad Name").json()["error"] == "invalid_model_reference"
    assert client.delete("/pleiades/admin/workers/none/models/a:1").json()["error"] == "worker_not_found"


def test_a_request_cannot_choose_the_registry_host_or_a_vram_figure():
    env = Env(registry=reader(mirror="mirror.internal:5000"))
    body = {**BODY, "mirror": "evil.example", "registry": "evil.example", "vram_gb": 1, "host": "evil.example"}
    assert make(env).post("/pleiades/admin/workers/w1/model-push", json=body).status_code == 200
    assert env.transport.sent == [("push", "w1", "qwen3:8b", "mirror.internal:5000")]
    assert not any(hasattr(proto, name) for name in ("MODEL_PUSH_VRAM", "MODEL_PUSH_HOST"))


def test_a_malformed_body_is_a_validation_error_that_does_not_echo_the_input(env):
    secret = "pld_wk_" + "S3cretValue" * 3
    response = make(env).post("/pleiades/admin/workers/w1/model-push", json={"model": secret, "override": "x"})
    assert response.status_code == 400 and secret not in response.text


def test_every_code_the_routes_raise_is_in_the_shared_list_and_the_error_table():
    import re
    from pathlib import Path

    import server.workers.model_push as push_module
    import server.workers.model_push_routes as routes_module

    raised = set(re.findall(r'_error\(\s*"([a-z_]+)"', Path(routes_module.__file__).read_text(encoding="utf-8")))
    constants = {v for k, v in vars(push_module).items() if k.isupper() and isinstance(v, str) and v in ERROR_TABLE}
    codes = raised | {c for c in constants if c in set(ERROR_CODES)}
    assert raised and codes <= set(ERROR_CODES)
    assert set(ERROR_CODES) <= set(ERROR_TABLE)
    assert len(ERROR_CODES) == len(set(ERROR_CODES))
    assert all(re.fullmatch(r"[a-z]+(_[a-z]+)*", code) for code in ERROR_CODES)
    # Every refusal the service can produce has a code in the list.
    for code in ("invalid_model_reference", "override_required", "worker_offline", "worker_revoked", "agent_too_old",
                 "runtime_not_supported", "runtime_not_safe", "push_in_progress", "insufficient_disk", "disk_unknown",
                 "cloud_model", "model_not_allowed", "model_not_found", "model_allocated", "worker_not_found"):  # fmt: skip
        assert code in ERROR_CODES


# --- admin only -------------------------------------------------------------------------------


def deny():
    raise HTTPException(403, detail={"code": "forbidden", "message": "Not an administrator."})


@pytest.mark.parametrize(("method", "path"), PUSH_ROUTES)
def test_a_caller_that_is_not_an_admin_gets_403_on_every_route(env, method, path):
    response = make(env, admin=deny).request(method, path, json=BODY if method == "POST" else None)
    assert response.status_code == 403
    assert env.transport.sent == [] and run(env.ops.list_for("w1")) == []


# --- not on the worker listener (Requirements 2.1, 5.1, 22.4) ---------------------------------


@pytest.mark.parametrize(("method", "path"), PUSH_ROUTES)
def test_no_push_route_is_a_worker_route(method, path):
    assert path not in WORKER_FILE_PATHS
    assert not path.startswith(WORKER_PREFIX) and not path.startswith(WORKER_FILE_PREFIX)
    assert route_class(path, method) == ADMIN_CLASS


@pytest.mark.parametrize(("method", "path"), PUSH_ROUTES)
@pytest.mark.parametrize("port", [4000, 4001])
def test_a_worker_or_client_port_request_to_a_push_route_is_404_and_does_nothing(env, method, path, port):
    client = make(env, port=port)
    response = client.request(method, path, json=BODY if method == "POST" else None, headers={"Authorization": "Bearer pld_wk_whatever"})
    assert response.status_code == 404 and response.json()["error"] == "not_found"
    assert env.transport.sent == [] and run(env.ops.list_for("w1")) == []


def test_every_route_of_the_router_is_classified_as_admin(env):
    router = build_router(env.service._registry, service=env.service, admin_dependency=lambda: ADMIN)
    assert len(router.routes) == 6
    for route in router.routes:
        for method in route.methods - {"HEAD", "OPTIONS"}:
            assert route_class(route.path.replace("{model:path}", "a:1").replace("{worker_id}", "w1").replace("{operation_id}", "1"), method) == ADMIN_CLASS


# --- no token, registration code or mirror credential (Requirements 7.3, 8.6, 22.5) ----------------


def test_no_audit_record_log_line_or_response_holds_a_token_a_registration_code_or_a_mirror_credential(env, caplog):
    caplog.set_level(logging.DEBUG)
    token = "pld_wk_" + "T0kenSentinel" * 3
    code = "pld_rc_" + "C0deSentinel" * 3
    credential = "m1rr0rS3cret"
    with pytest.raises(RegistryConfigError) as config_error:
        RegistrySettings.from_env({"PLEIADES_REGISTRY_MIRROR": f"svc:{credential}@mirror.internal"})
    assert credential not in str(config_error.value)

    client = make(env)
    headers = {"Authorization": f"Bearer {token}"}
    responses = [
        client.post("/pleiades/admin/workers/w1/model-push", json={"model": token}, headers=headers),  # a token typed as a model
        client.post("/pleiades/admin/workers/w1/model-push/preflight", json={"model": code}, headers=headers),
        client.post("/pleiades/admin/workers/w1/model-push", json=BODY, headers=headers),
        client.delete(f"/pleiades/admin/workers/w1/models/{token}", headers=headers),
        client.post(f"/pleiades/admin/workers/{code}/model-push", json=BODY, headers=headers),
    ]
    operation = responses[2].json()["operation"]
    responses.append(client.post(f"/pleiades/admin/workers/w1/model-push/{operation['id']}/cancel", headers=headers))
    run(env.service.on_push_result("w1", proto.ModelPushResult("qwen3:8b", "failed", code="stalled")))
    run(env.service.on_worker_disconnected("w1"))

    audit = json.dumps([(e.actor, e.action, e.target, e.origin_ip, e.result, dict(e.details)) for e in env.audit.events], default=str)
    rows = json.dumps([r.body() for r in run(env.ops.list_for("w1", limit=100))], default=str)
    # The log lines of the Gateway and of its registry client. The URLs the test client logs are not the Gateway's.
    logs = "\n".join(r.getMessage() for r in caplog.records if r.name not in ("httpx2", "asyncio"))
    everything = "\n".join([audit, rows, logs, *(r.text for r in responses), repr(env.transport.sent)])
    for secret in (token, code, credential, "T0kenSentinel", "C0deSentinel"):
        assert secret not in everything
    # The typed token was refused and stored in a redacted form, so the check above looks at real data.
    assert env.audit.events and any("[REDACTED]" in r for r in (audit, rows))
