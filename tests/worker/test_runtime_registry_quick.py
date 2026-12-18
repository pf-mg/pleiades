import logging
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
from runtimes.base import GenParams, GenResult, RuntimeHealth
from runtimes.registry import RuntimeRegistry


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


def _outage_records(caplog):
    return [r for r in caplog.records if "not available" in r.getMessage() or "No local runtime" in r.getMessage()]


def test_outage_is_logged_once_until_the_runtime_answers_again(caplog):
    o = FakeRuntime("ollama", ["a"], up=True)
    v = FakeRuntime("vllm", up=False)
    with caplog.at_level(logging.INFO):
        reg = RuntimeRegistry({"ollama": o, "vllm": v}, mode="auto")
        for _ in range(5):
            reg.refresh()
        assert len([r for r in _outage_records(caplog) if "vllm" in r.getMessage()]) == 1
        v.up = True
        reg.refresh()
        v.up = False
        reg.refresh()
        reg.refresh()
    assert len([r for r in _outage_records(caplog) if "vllm" in r.getMessage()]) == 2


def test_no_runtime_warning_is_logged_once_per_outage(caplog):
    o = FakeRuntime("ollama", ["a"], up=False)
    with caplog.at_level(logging.INFO):
        reg = RuntimeRegistry({"ollama": o}, mode="ollama")
        for _ in range(4):
            reg.refresh()
        assert len(_outage_records(caplog)) == 1
        o.up = True
        reg.refresh()
        o.up = False
        reg.refresh()
    assert len(_outage_records(caplog)) == 2


def test_windows_vllm_hint_stays(caplog):
    v = FakeRuntime("vllm", up=False)
    with caplog.at_level(logging.WARNING):
        RuntimeRegistry({"vllm": v}, mode="vllm", platform_is_windows=True)
    assert "WSL2" in caplog.text
