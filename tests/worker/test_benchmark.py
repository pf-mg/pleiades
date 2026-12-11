"""Worker benchmark: fixed prompts, concurrency levels, percentiles, out of memory, CLI command (Requirement 24)."""
import asyncio
import json

import httpx
import pytest

from cli import benchmark, commands, state
from cli.benchmark import BenchmarkError, load_prompts, percentile, run_benchmark
from runtimes.base import OUT_OF_MEMORY, RuntimeStreamError, StreamEvent, is_out_of_memory


class FakeAdapter:
    name = "ollama"

    def __init__(self, fail_above=None, fail_code=OUT_OF_MEMORY, always_fail=False):
        self.fail_above = fail_above
        self.fail_code = fail_code
        self.always_fail = always_fail
        self.active = 0
        self.peak = 0
        self.prompts = []

    async def astream_chat(self, model, messages, params, timeout=600):
        self.prompts.append(messages[0]["content"])
        self.active += 1
        self.peak = max(self.peak, self.active)
        try:
            if self.always_fail or (self.fail_above and self.peak > self.fail_above):
                raise RuntimeStreamError(self.fail_code, False)
            await asyncio.sleep(0.01)
            yield StreamEvent(delta="a")
            await asyncio.sleep(0.01)
            yield StreamEvent(delta="b")
            yield StreamEvent(finish_reason="stop", usage={"prompt_tokens": 5, "completion_tokens": 10})
        finally:
            self.active -= 1


def probe():
    return (6.5, 17.25)


def test_prompt_set_is_fixed_and_has_no_user_data():
    prompts, max_tokens = load_prompts()
    assert len(prompts) >= 4 and max_tokens > 0
    assert json.loads(benchmark.PROMPTS_FILE.read_text(encoding="utf-8"))["version"] == 1


def test_percentile_interpolates():
    assert percentile([10.0], 0.95) == 10.0
    assert percentile([1.0, 2.0, 3.0, 4.0], 0.5) == 2.5
    assert percentile([0.0, 100.0], 0.95) == pytest.approx(95.0)


def test_out_of_memory_markers():
    assert is_out_of_memory('{"error":"model requires more system memory (9.0 GiB) than is available (4.0 GiB)"}')
    assert is_out_of_memory("CUDA out of memory")
    assert not is_out_of_memory("model not found")


def test_levels_report_tokens_ttft_and_vram():
    adapter = FakeAdapter()
    report = asyncio.run(run_benchmark(adapter, "m", levels=(1, 4, 16), prompt_count=2, max_tokens=8, probe=probe))
    assert [r.concurrency for r in report.levels] == [1, 4, 16]
    assert adapter.peak == 16  # the highest level really ran 16 requests at once
    for row in report.levels:
        assert row.fits and row.tokens_per_second > 0
        assert 0 < row.ttft_p50_ms <= row.ttft_p95_ms
        assert row.peak_vram_gb == 6.5
    assert report.levels[2].requests == 16
    assert set(adapter.prompts) <= set(load_prompts()[0][:2])  # only the fixed prompts are used


def test_does_not_fit_records_free_vram_and_stops():
    report = asyncio.run(run_benchmark(FakeAdapter(fail_above=1), "m", levels=(1, 4, 16), prompt_count=2, max_tokens=8, probe=probe))
    assert [r.concurrency for r in report.levels] == [1, 4]
    assert report.levels[0].fits
    assert report.levels[1].fits is False and report.levels[1].peak_vram_gb == 17.25
    assert report.levels[1].tokens_per_second is None


def test_warm_up_out_of_memory_means_does_not_fit():
    report = asyncio.run(run_benchmark(FakeAdapter(always_fail=True), "m", levels=(4, 1), probe=probe))
    assert len(report.levels) == 1 and report.levels[0].fits is False and report.levels[0].peak_vram_gb == 17.25


def test_other_runtime_errors_fail_the_benchmark():
    with pytest.raises(BenchmarkError) as error:
        asyncio.run(run_benchmark(FakeAdapter(always_fail=True, fail_code="runtime_unavailable"), "m", probe=probe))
    assert error.value.code == "runtime_unavailable"


def test_unsustained_level_is_skipped_not_stored():
    report = asyncio.run(
        run_benchmark(FakeAdapter(fail_above=1, fail_code="runtime_timeout"), "m", levels=(1, 4), prompt_count=2, max_tokens=8, probe=probe)
    )
    assert [r.concurrency for r in report.levels] == [1]
    assert report.skipped == [{"concurrency": 4, "code": "runtime_timeout"}]


@pytest.fixture()
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("PLEIADES_WORKER_HOME", str(tmp_path / "state"))
    return tmp_path / "state"


def _patch_runtime(monkeypatch, adapter):
    class Registry:
        def resolve(self, model):
            return adapter if model == "m" else None

    monkeypatch.setattr(commands, "build_registry", lambda settings: Registry())
    monkeypatch.setattr(commands, "security_reports", lambda settings, registry: {"runtimes": {"ollama": {"ok": True, "issues": []}}})
    monkeypatch.setattr(benchmark, "gpu_memory_gb", probe)
    real = commands.run_benchmark

    def fast(*args, **kwargs):
        return real(*args, probe=probe, **kwargs)

    monkeypatch.setattr(commands, "run_benchmark", fast)


def test_cli_prints_and_uploads_the_result(home, monkeypatch, capsys):
    _patch_runtime(monkeypatch, FakeAdapter())
    state.save_token("pld_wk_" + "x" * 20)
    state.save_config({"server_url": "http://s:4001", "worker_id": "w1", "name": "box"})
    sent = {}

    def handler(request: httpx.Request) -> httpx.Response:
        sent["path"], sent["auth"], sent["body"] = request.url.path, request.headers["authorization"], json.loads(request.content)
        return httpx.Response(201, json={"stored": 2})

    monkeypatch.setattr(commands, "_http", lambda server_url, timeout=20: httpx.Client(transport=httpx.MockTransport(handler)))
    code = commands.main(["benchmark", "m", "--levels", "1,4", "--prompts", "2", "--max-tokens", "8"])
    out = capsys.readouterr().out
    assert code == 0 and "Result sent" in out
    assert sent["path"] == "/pleiades/worker/benchmarks" and sent["auth"].startswith("Bearer pld_wk_")
    assert sent["body"]["model"] == "m" and sent["body"]["runtime"] == "ollama"
    assert [lv["concurrency"] for lv in sent["body"]["levels"]] == [1, 4]
    assert not (state.state_dir() / state.BENCHMARK_LOCK).exists()


def test_cli_without_registration_only_prints(home, monkeypatch, capsys):
    _patch_runtime(monkeypatch, FakeAdapter())
    assert commands.main(["benchmark", "m", "--levels", "1", "--prompts", "1", "--max-tokens", "4"]) == 0
    assert "tokens/s" in capsys.readouterr().out


def test_cli_refuses_unknown_model_and_busy_worker(home, monkeypatch, capsys):
    _patch_runtime(monkeypatch, FakeAdapter())
    assert commands.main(["benchmark", "other"]) == 1
    assert "not served" in capsys.readouterr().err
    monkeypatch.setattr(commands, "IDLE_WAIT_SECONDS", 0)
    state.write_status(connected=True, active_jobs=1)
    assert commands.main(["benchmark", "m", "--levels", "1"]) == 1
    assert "jobs in progress" in capsys.readouterr().err
    assert commands.main(["benchmark", "m", "--levels", "0"]) == 1


def test_benchmark_lock_marks_the_agent_busy(home):
    assert not state.benchmark_active()
    with state.benchmark_lock():
        assert state.benchmark_active()
    assert not state.benchmark_active()
