import logging
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.modules.pop("app", None)
sys.path.insert(0, str(ROOT / "pleiades-worker"))
from app.runtime.base import GenParams, GenResult, RuntimeHealth
from app.runtime.registry import RuntimeRegistry


class FakeRuntime:
    def __init__(self, name, models=None, up=True):
        self.name, self.models, self.up, self.calls = name, models or [], up, 0
        self.base_url = f"http://127.0.0.1/{name}"

    def health_check(self):
        return RuntimeHealth(ok=self.up)

    def list_models(self):
        self.calls += 1
        if not self.up:
            raise ConnectionError("down")
        return self.models

    def generate(self, model, messages, params: GenParams):
        return GenResult(text="x")


def make(mode, o_up=True, v_up=True):
    o = FakeRuntime("ollama", ["a", "both"], o_up)
    v = FakeRuntime("vllm", ["b", "both"], v_up)
    return o, v, RuntimeRegistry({"ollama": o, "vllm": v}, mode=mode)


def test_auto_activates_reachable_runtimes():
    o, v, reg = make("auto", v_up=False)
    assert [r.name for r in reg.active_runtimes()] == ["ollama"]
    assert reg.resolve("b") is None


def test_forced_mode_does_not_probe_other():
    o, v, reg = make("vllm")
    assert o.calls == 0
    assert [r.name for r in reg.active_runtimes()] == ["vllm"]


def test_preference_breaks_ties_and_refresh_picks_up_runtime():
    o, v, reg = make("auto", o_up=False)
    assert reg.resolve("both").name == "vllm"
    o.up = True
    reg.refresh()
    assert reg.resolve("both").name == "ollama"
    assert reg.resolve("b").name == "vllm"


def test_none_available_does_not_fail_and_logs_windows_hint(caplog):
    o = FakeRuntime("ollama", up=False)
    v = FakeRuntime("vllm", up=False)
    with caplog.at_level(logging.WARNING):
        reg = RuntimeRegistry({"ollama": o, "vllm": v}, mode="vllm", platform_is_windows=True)
    assert reg.active_runtimes() == []
    assert "WSL2" in caplog.text
