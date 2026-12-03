import sys
from pathlib import Path

import httpx

ROOT = Path(__file__).resolve().parents[2]
sys.modules.pop("app", None)
sys.path.insert(0, str(ROOT / "pleiades-worker"))
from app.executor import WorkerExecutor
from app.runtime.base import GenResult, RuntimeHealth
from app.runtime.registry import RuntimeRegistry
from app.runtime.vllm import VllmRuntimeError

MSG = [{"role": "user", "content": "secret prompt"}]


class FakeRuntime:
    def __init__(self, name, models, error=None):
        self.name = name
        self.models = models
        self.error = error
        self.calls = 0

    def health_check(self):
        return RuntimeHealth(ok=True)

    def list_models(self):
        return self.models

    def generate(self, model, messages, params):
        self.calls += 1
        if self.error:
            raise self.error
        return GenResult(text=f"{self.name}:{model}", raw={})


def build(error=None, **kw):
    ollama = FakeRuntime("ollama", ["a"])
    vllm = FakeRuntime("vllm", ["b"], error)
    registry = RuntimeRegistry({"ollama": ollama, "vllm": vllm}, mode="auto")
    return WorkerExecutor(registry, ["a", "b", "c"], **kw), ollama, vllm


def test_routes_to_correct_runtime():
    ex, ollama, vllm = build()
    assert ex.execute("b", MSG)["response"] == "vllm:b"
    assert (ollama.calls, vllm.calls) == (0, 1)


def test_unknown_model_calls_no_runtime():
    ex, ollama, vllm = build()
    res = ex.execute("c", MSG)
    assert res["error_type"] == "model_not_authorized"
    assert ollama.calls == vllm.calls == 0


def test_local_check_precedes_runtime():
    ex, ollama, vllm = build()
    ex.locally_shared_models = set()
    assert ex.execute("a", MSG)["error_type"] == "model_not_authorized"
    assert ollama.calls == 0


def test_error_mapping_without_leaks():
    for err, expected in [
        (VllmRuntimeError("runtime_timeout", "timeout"), "runtime_timeout"),
        (VllmRuntimeError("runtime_unavailable", "http_500"), "runtime_unavailable"),
        (httpx.ReadTimeout("secret prompt"), "runtime_timeout"),
        (httpx.ConnectError("secret prompt"), "runtime_unavailable"),
    ]:
        ex, _, _ = build(error=err)
        res = ex.execute("b", MSG)
        assert res["ok"] is False and res["error_type"] == expected
        assert "secret prompt" not in res["message"]


def test_strict_blocks_unsafe_runtime():
    ex, _, vllm = build(runtime_blocked=lambda name: name == "vllm")
    assert ex.execute("b", MSG)["error_type"] == "model_not_authorized"
    assert vllm.calls == 0
