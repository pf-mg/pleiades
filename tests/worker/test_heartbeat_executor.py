"""Heartbeat advertisement, 404 fallback and executor routing/error mapping (task 10.8)."""
import asyncio
import json
import sys
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "pleiades-worker"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from app import heartbeat  # noqa: E402
from app.config import WorkerSettings  # noqa: E402
from app.executor import WorkerExecutor  # noqa: E402
from app.runtime.registry import RuntimeRegistry  # noqa: E402
from app.runtime.vllm import VllmRuntimeError  # noqa: E402
from fakes import FakeOllamaRuntime, FakeVllmRuntime, _FakeServer  # noqa: E402

SECRET_KEY = "sk-vllm-secret-key"
MSG = [{"role": "user", "content": "secret prompt"}]


def make_settings(**kw) -> WorkerSettings:
    return WorkerSettings(_env_file=None, **kw)


def fake_security(safe=None, warnings=None):
    """validate_runtime_security replacement: `safe` maps runtime name -> bool."""
    safe = safe or {}

    def validate(adapter, url, timeout=5, strict=False):
        name = adapter if isinstance(adapter, str) else adapter.name
        ok = safe.get(name, True)
        return {"runtime": name, "url": url, "safe_to_use": ok, "warnings": list((warnings or {}).get(name, []))}

    return validate


@pytest.fixture
def patch_security(monkeypatch):
    def apply(safe=None, warnings=None):
        monkeypatch.setattr(heartbeat, "validate_runtime_security", fake_security(safe, warnings))

    return apply


def registry_for(ollama_models=(), vllm_models=(), mode="auto"):
    ollama = FakeOllamaRuntime(list(ollama_models))
    vllm = FakeVllmRuntime(list(vllm_models))
    return RuntimeRegistry({"ollama": ollama, "vllm": vllm}, mode=mode), ollama, vllm


# ------------------------------------------------------------ build_advertisement
def test_models_have_runtime_and_match_local_models(patch_security):
    patch_security()
    reg, _, _ = registry_for(["a", "b"], ["c"])
    ad = heartbeat.build_advertisement(make_settings(), reg)
    assert ad["models"] == [
        {"name": "a", "runtime": "ollama"},
        {"name": "b", "runtime": "ollama"},
        {"name": "c", "runtime": "vllm"},
    ]
    assert ad["local_models"] == [m["name"] for m in ad["models"]]


def test_security_has_both_runtimes_and_legacy_alias(patch_security):
    patch_security()
    reg, _, _ = registry_for(["a"], ["c"])
    ad = heartbeat.build_advertisement(make_settings(), reg)
    assert set(ad["security"]) == {"ollama", "vllm"}
    assert ad["ollama_security"] == ad["security"]["ollama"]
    assert ad["security"]["vllm"]["safe_to_use"] is True


def test_inactive_runtime_reported_unavailable(patch_security):
    patch_security()
    reg, _, _ = registry_for(["a"], mode="ollama")
    ad = heartbeat.build_advertisement(make_settings(worker_runtime="ollama"), reg)
    assert ad["security"]["vllm"] == {"runtime": "vllm", "safe_to_use": False, "warnings": ["runtime_unavailable"]}
    assert [m["runtime"] for m in ad["models"]] == ["ollama"]


def test_strict_hides_models_of_unsafe_runtime(patch_security):
    patch_security(safe={"vllm": False}, warnings={"vllm": ["vllm_no_api_key"]})
    reg, _, _ = registry_for(["a"], ["c"])
    ad = heartbeat.build_advertisement(make_settings(), reg)
    assert heartbeat.is_strict(make_settings())
    assert ad["local_models"] == ["a"]
    assert ad["security"]["vllm"]["safe_to_use"] is False


def test_warn_only_advertises_unsafe_runtime(patch_security):
    patch_security(safe={"vllm": False}, warnings={"vllm": ["vllm_no_api_key"]})
    reg, _, _ = registry_for(["a"], ["c"])
    settings = make_settings(PLEIADES_WARN_ONLY_OLLAMA_SECURITY=True)
    ad = heartbeat.build_advertisement(settings, reg)
    assert not heartbeat.is_strict(settings)
    assert ad["local_models"] == ["a", "c"]
    assert ad["security"]["vllm"]["warnings"] == ["vllm_no_api_key"]


def test_strict_flag_passed_to_security_check(monkeypatch):
    seen = []

    def validate(adapter, url, timeout=5, strict=False):
        seen.append(strict)
        return {"runtime": adapter.name, "safe_to_use": True, "warnings": []}

    monkeypatch.setattr(heartbeat, "validate_runtime_security", validate)
    reg, _, _ = registry_for(["a"], mode="ollama")
    heartbeat.build_advertisement(make_settings(PLEIADES_STRICT_LOCAL_OLLAMA=False), reg)
    heartbeat.build_advertisement(make_settings(), reg)
    assert seen == [False, True]


def test_duplicate_model_uses_default_preference(patch_security):
    patch_security()
    reg, _, _ = registry_for(["x", "a"], ["x"])
    ad = heartbeat.build_advertisement(make_settings(), reg)
    assert ad["models"].count({"name": "x", "runtime": "ollama"}) == 1
    assert all(m["name"] != "x" or m["runtime"] == "ollama" for m in ad["models"])
    assert len(ad["models"]) == len({m["name"] for m in ad["models"]})


def test_duplicate_model_uses_configured_preference(patch_security):
    patch_security()
    reg, _, _ = registry_for(["x", "a"], ["x"])
    ad = heartbeat.build_advertisement(make_settings(PLEIADES_WORKER_RUNTIME_PREFERENCE="vllm,ollama"), reg)
    assert {"name": "x", "runtime": "vllm"} in ad["models"]
    assert {"name": "x", "runtime": "ollama"} not in ad["models"]
    assert ad["local_models"] == ["x", "a"]


def test_whitelist_applies_to_both_runtimes(patch_security):
    patch_security()
    reg, _, _ = registry_for(["a", "b"], ["c", "d"])
    ad = heartbeat.build_advertisement(make_settings(PLEIADES_ALLOWED_MODELS="a, d"), reg)
    assert ad["locally_shared_models"] == ["a", "d"]
    assert ad["local_models"] == ["a", "b", "c", "d"]
    ad = heartbeat.build_advertisement(make_settings(PLEIADES_SHARE_ALL_MODELS=True), reg)
    assert ad["locally_shared_models"] == ["a", "b", "c", "d"]
    ad = heartbeat.build_advertisement(make_settings(), reg)
    assert ad["locally_shared_models"] == []


def test_vllm_api_key_never_in_advertisement(patch_security):
    patch_security()
    reg, _, vllm = registry_for(["a"], ["c"])
    vllm.api_key = SECRET_KEY
    settings = make_settings(PLEIADES_VLLM_API_KEY=SECRET_KEY)
    ad = heartbeat.build_advertisement(settings, reg)
    body = {**heartbeat.worker_identity("w1", "name"), "local_api_url": settings.advertised_local_api_url, **ad}
    assert SECRET_KEY not in json.dumps(body)
    assert SECRET_KEY not in repr(settings)


def test_worker_identity_sends_new_and_legacy_keys():
    assert heartbeat.worker_identity("w1") == {"worker_id": "w1", "node_id": "w1"}
    full = heartbeat.worker_identity("w1", "n")
    assert full["worker_name"] == full["node_name"] == "n"


# ------------------------------------------------------------ post_with_fallback
class RouteServer(_FakeServer):
    def __init__(self, statuses):
        super().__init__()
        self.statuses = statuses  # path -> status

    def route(self, method, path, headers, body):
        return self.statuses.get(path, 404), {"path": path}


def post(server, path="/worker/heartbeat", legacy="/heartbeat", body=None):
    settings = make_settings(PLEIADES_API_URL=server.base_url + "/", PLEIADES_WORKER_TOKEN="tok")

    async def run():
        async with httpx.AsyncClient(timeout=5, trust_env=False) as client:
            return await heartbeat.post_with_fallback(client, settings, path, legacy, body or {"worker_id": "w1"})

    return asyncio.run(run())


def test_post_uses_new_route_when_available():
    with RouteServer({"/worker/heartbeat": 200, "/heartbeat": 200}) as srv:
        res = post(srv)
        assert res.status_code == 200
        assert [r["path"] for r in srv.requests] == ["/worker/heartbeat"]
        assert srv.requests[0]["headers"]["Authorization"] == "Bearer tok"
        assert srv.requests[0]["body"] == {"worker_id": "w1"}


def test_post_falls_back_to_legacy_on_404():
    with RouteServer({"/heartbeat": 200}) as srv:
        res = post(srv)
        assert res.status_code == 200
        assert [r["path"] for r in srv.requests] == ["/worker/heartbeat", "/heartbeat"]
        assert srv.requests[1]["headers"]["Authorization"] == "Bearer tok"
        assert srv.requests[1]["body"] == {"worker_id": "w1"}


def test_post_does_not_fall_back_on_other_errors():
    with RouteServer({"/worker/heartbeat": 500, "/heartbeat": 200}) as srv:
        assert post(srv).status_code == 500
        assert [r["path"] for r in srv.requests] == ["/worker/heartbeat"]


def test_post_returns_legacy_404_when_both_missing():
    with RouteServer({}) as srv:
        assert post(srv).status_code == 404
        assert len(srv.requests) == 2


# ------------------------------------------------------------ executor
class Boom(FakeVllmRuntime):
    def __init__(self, error):
        super().__init__(["b"])
        self.error = error

    def generate(self, model, messages, params):
        self.calls += 1
        raise self.error


def build_executor(vllm=None, shared=("a", "b", "c"), **kw):
    ollama = FakeOllamaRuntime(["a"], reply="from-ollama")
    vllm = vllm or FakeVllmRuntime(["b"], reply="from-vllm")
    reg = RuntimeRegistry({"ollama": ollama, "vllm": vllm}, mode="auto")
    return WorkerExecutor(reg, list(shared), **kw), ollama, vllm


def test_executor_routes_to_owning_runtime():
    ex, ollama, vllm = build_executor()
    assert ex.execute("a", MSG)["response"] == "from-ollama"
    assert ex.execute("b", MSG)["response"] == "from-vllm"
    assert len(ollama.generate_calls) == 1 and len(vllm.generate_calls) == 1
    assert vllm.generate_calls[0][0] == "b"


def test_executor_unknown_model_not_authorized_without_calls():
    ex, ollama, vllm = build_executor()
    res = ex.execute("c", MSG)  # shared locally but served by no runtime
    assert res["ok"] is False and res["error_type"] == "model_not_authorized"
    assert not ollama.generate_calls and not vllm.generate_calls


def test_executor_check_order_local_then_server_then_runtime():
    ex, ollama, _ = build_executor(shared=["b"], server_allowed_models=["a"])
    assert "worker" in ex.execute("a", MSG)["message"]  # local sharing first
    ex.locally_shared_models = {"a", "b"}
    assert "server" in ex.execute("b", MSG)["message"]  # then central policy
    assert not ollama.generate_calls


def test_runtime_blocked_prevents_generate_but_not_other_runtime():
    ex, ollama, vllm = build_executor(runtime_blocked=lambda name: name == "vllm")
    res = ex.execute("b", MSG)
    assert res["ok"] is False and res["error_type"] == "model_not_authorized"
    assert not vllm.generate_calls
    assert ex.execute("a", MSG)["ok"] is True


def test_runtime_blocked_checked_only_after_local_checks():
    calls = []
    ex, _, _ = build_executor(shared=[], runtime_blocked=lambda n: calls.append(n) or True)
    assert ex.execute("b", MSG)["error_type"] == "model_not_authorized"
    assert calls == []


@pytest.mark.parametrize(
    "error,expected",
    [
        (VllmRuntimeError("runtime_timeout", "timeout"), "runtime_timeout"),
        (VllmRuntimeError("runtime_unavailable", "http_500"), "runtime_unavailable"),
        (VllmRuntimeError("something_else", "weird"), "runtime_unavailable"),
        (httpx.ReadTimeout("secret prompt"), "runtime_timeout"),
        (httpx.ConnectError("secret prompt"), "runtime_unavailable"),
        (httpx.HTTPStatusError("secret prompt", request=None, response=None), "runtime_unavailable"),
        (ConnectionRefusedError("secret prompt"), "runtime_unavailable"),
    ],
)
def test_error_mapping_does_not_leak_prompt_or_key(error, expected):
    ex, _, _ = build_executor(vllm=Boom(error))
    res = ex.execute("b", MSG)
    assert res["ok"] is False and res["error_type"] == expected
    assert "secret prompt" not in json.dumps(res)
    assert "vllm" in res["message"]


def test_real_http_error_and_timeout_map_via_fake_server():
    from app.runtime.vllm import VllmRuntime
    from fakes import FakeVllmServer

    with FakeVllmServer(models=["b"], api_key=SECRET_KEY) as srv:
        runtime = VllmRuntime(srv.base_url, api_key=SECRET_KEY)
        reg = RuntimeRegistry({"vllm": runtime}, mode="vllm")
        ex = WorkerExecutor(reg, ["b"])
        assert ex.execute("b", MSG)["ok"] is True
        srv.status = 500
        res = ex.execute("b", MSG)
        assert res["error_type"] == "runtime_unavailable"
        assert SECRET_KEY not in json.dumps(res) and "secret prompt" not in json.dumps(res)
