import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
from cli.executor import WorkerExecutor
from runtimes.base import GenParams, GenResult, RuntimeHealth
from runtimes.registry import RuntimeRegistry


class FakeRuntime:
    name = "fake"

    def health_check(self):
        return RuntimeHealth(ok=True)

    def list_models(self):
        return ["qwen"]

    def generate(self, model: str, messages: list[dict], params: GenParams):
        return GenResult(text="ok", raw={"model": model})


def _executor(shared, central):
    registry = RuntimeRegistry({"fake": FakeRuntime()}, mode="auto")
    return WorkerExecutor(registry, shared, central)


def test_executor_uses_runtime_interface():
    result = _executor(["qwen"], ["qwen"]).execute("qwen", [{"role": "user", "content": "hi"}])
    assert result["ok"] is True
    assert result["response"] == "ok"


def test_executor_rejects_unshared_model():
    result = _executor([], ["qwen"]).execute("qwen", [])
    assert result["ok"] is False
    assert result["error_type"] == "model_not_authorized"
