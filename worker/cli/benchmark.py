"""Model benchmark.

Runs a fixed, versioned prompt set (``benchmark_prompts.json``, no user data) against one model on the local
runtime at several concurrency levels. For each level it reports tokens per second (all completion tokens
divided by the wall time), time to first token (p50 and p95) and the peak GPU memory in use on the machine
while the level ran. A level the runtime cannot hold is reported as "does not fit" with the free GPU memory.

The benchmark never logs or stores prompts or answers. The caller must make sure no job is running.
"""
from __future__ import annotations

import asyncio
import json
import math
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Callable, Optional

from runtimes.base import OUT_OF_MEMORY, RuntimeStreamError

from .system_info import gpu_memory_gb

PROMPTS_FILE = Path(__file__).with_name("benchmark_prompts.json")
DEFAULT_LEVELS = (1, 4, 16)
MAX_LEVEL = 64
SAMPLE_SECONDS = 0.5
REQUEST_TIMEOUT_SECONDS = 300.0


class BenchmarkError(Exception):
    """The benchmark could not run. ``code`` is safe to log and to send to the server."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def load_prompts(path: Path = PROMPTS_FILE) -> tuple[list[str], int]:
    """The fixed prompts and the default output limit."""
    data = json.loads(path.read_text(encoding="utf-8"))
    prompts = [p for p in data["prompts"] if isinstance(p, str) and p.strip()]
    if not prompts:
        raise BenchmarkError("no_prompts")
    return prompts, int(data.get("max_tokens") or 128)


def percentile(values: list[float], fraction: float) -> float:
    """Linear interpolation between the closest ranks. ``values`` must not be empty."""
    ordered = sorted(values)
    position = (len(ordered) - 1) * fraction
    low, high = math.floor(position), math.ceil(position)
    return ordered[low] + (ordered[high] - ordered[low]) * (position - low)


class VramSampler:
    """Polls the GPU memory in a thread and keeps the peak. Does nothing without an NVIDIA GPU."""

    def __init__(self, probe: Callable[[], Optional[tuple[float, float]]] = gpu_memory_gb) -> None:
        self._probe = probe
        self._stop = threading.Event()
        self._thread: Optional[threading.Thread] = None
        self.peak_used: Optional[float] = None
        self.free: Optional[float] = None

    def _sample(self) -> None:
        reading = self._probe()
        if reading is None:
            return
        used, free = reading
        self.peak_used = used if self.peak_used is None else max(self.peak_used, used)
        self.free = free

    def _loop(self) -> None:
        while not self._stop.is_set():
            self._sample()
            self._stop.wait(SAMPLE_SECONDS)

    def __enter__(self) -> "VramSampler":
        self._sample()
        self._thread = threading.Thread(target=self._loop, daemon=True)
        self._thread.start()
        return self

    def __exit__(self, *exc: object) -> None:
        self._stop.set()
        if self._thread is not None:
            self._thread.join(timeout=5)
        self._sample()


@dataclass
class LevelResult:
    concurrency: int
    fits: bool = True
    tokens_per_second: Optional[float] = None
    ttft_p50_ms: Optional[float] = None
    ttft_p95_ms: Optional[float] = None
    peak_vram_gb: Optional[float] = None  # when ``fits`` is false: the free GPU memory
    requests: int = 0

    def as_row(self) -> dict[str, Any]:
        return {
            "concurrency": self.concurrency,
            "fits": self.fits,
            "tokens_per_second": self.tokens_per_second,
            "ttft_p50_ms": self.ttft_p50_ms,
            "ttft_p95_ms": self.ttft_p95_ms,
            "peak_vram_gb": self.peak_vram_gb,
        }


@dataclass
class BenchmarkReport:
    model: str
    runtime: str
    levels: list[LevelResult] = field(default_factory=list)
    skipped: list[dict[str, Any]] = field(default_factory=list)  # levels the runtime did not sustain

    def as_payload(self) -> dict[str, Any]:
        return {"model": self.model, "runtime": self.runtime, "levels": [r.as_row() for r in self.levels]}


async def _stream(adapter: Any, model: str, messages: list[dict], params: dict):
    """Stream one request through the runtime contract (``stream_chat``) and yield events with ``delta``,
    ``reasoning_delta`` and ``usage``. An adapter that only has the older ``astream_chat`` is still accepted."""
    if hasattr(adapter, "stream_chat"):
        request = {"model": model, "messages": messages, "params": params, "timeout": REQUEST_TIMEOUT_SECONDS}
        async for chunk in adapter.stream_chat(request):
            yield _Event(chunk.content, chunk.reasoning, chunk.usage)
        return
    async for event in adapter.astream_chat(model, messages, params, timeout=REQUEST_TIMEOUT_SECONDS):
        yield event


@dataclass
class _Event:
    delta: str = ""
    reasoning_delta: str = ""
    usage: Optional[dict] = None


async def _one_request(adapter: Any, model: str, prompt: str, max_tokens: int) -> tuple[float, int]:
    """Returns ``(time to first token in ms, completion tokens)``."""
    started = time.perf_counter()
    first: Optional[float] = None
    chunks = 0
    tokens = 0
    params = {"temperature": 0, "seed": 1, "max_tokens": max_tokens}
    messages = [{"role": "user", "content": prompt}]
    async for event in _stream(adapter, model, messages, params):
        if event.delta or event.reasoning_delta:
            chunks += 1
            if first is None:
                first = time.perf_counter()
        if event.usage:
            tokens = int(event.usage.get("completion_tokens") or 0)
    if first is None:
        raise RuntimeStreamError("runtime_invalid_response")
    return (first - started) * 1000, tokens or chunks


def _failure_code(error: BaseException) -> str:
    return error.code if isinstance(error, RuntimeStreamError) else "worker_error"


async def _run_level(
    adapter: Any, model: str, level: int, prompts: list[str], max_tokens: int, probe: Callable[[], Optional[tuple[float, float]]]
) -> tuple[Optional[LevelResult], Optional[str]]:
    """One concurrency level. Returns ``(result, None)``, or ``(None, error code)`` when it was not sustained."""
    total = max(level, len(prompts))
    gate = asyncio.Semaphore(level)

    async def work(index: int) -> tuple[float, int]:
        async with gate:
            return await _one_request(adapter, model, prompts[index % len(prompts)], max_tokens)

    sampler = VramSampler(probe)
    started = time.perf_counter()
    with sampler:
        outcomes = await asyncio.gather(*(work(i) for i in range(total)), return_exceptions=True)
    elapsed = time.perf_counter() - started
    failures = [o for o in outcomes if isinstance(o, BaseException)]
    for failure in failures:
        if isinstance(failure, asyncio.CancelledError):
            raise failure
    if any(isinstance(f, RuntimeStreamError) and f.code == OUT_OF_MEMORY for f in failures):
        free = None if sampler.free is None else round(sampler.free, 2)
        return LevelResult(level, fits=False, peak_vram_gb=free, requests=total), None
    if failures:
        return None, _failure_code(failures[0])
    done = [o for o in outcomes if not isinstance(o, BaseException)]
    ttfts = [t for t, _ in done]
    tokens = sum(n for _, n in done)
    return (
        LevelResult(
            level,
            tokens_per_second=round(tokens / elapsed, 2) if elapsed > 0 else None,
            ttft_p50_ms=round(percentile(ttfts, 0.5), 1),
            ttft_p95_ms=round(percentile(ttfts, 0.95), 1),
            peak_vram_gb=None if sampler.peak_used is None else round(sampler.peak_used, 2),
            requests=total,
        ),
        None,
    )


async def run_benchmark(
    adapter: Any,
    model: str,
    *,
    levels: tuple[int, ...] = DEFAULT_LEVELS,
    prompt_count: Optional[int] = None,
    max_tokens: Optional[int] = None,
    probe: Callable[[], Optional[tuple[float, float]]] = gpu_memory_gb,
    progress: Optional[Callable[[str], None]] = None,
) -> BenchmarkReport:
    """Measure ``model`` on ``adapter`` at each concurrency level, from the lowest up.

    ``prompt_count`` and ``max_tokens`` shorten the run. A level that hits an out of memory error is recorded as
    "does not fit" and the higher levels are not tried.
    """
    prompts, default_tokens = load_prompts()
    if prompt_count is not None:
        prompts = prompts[: max(1, prompt_count)]
    limit = max_tokens or default_tokens
    ordered = sorted({min(MAX_LEVEL, max(1, int(level))) for level in levels})
    say = progress or (lambda _message: None)
    report = BenchmarkReport(model=model, runtime=str(getattr(adapter, "name", "")))

    say("warming up the model")
    try:
        await _one_request(adapter, model, prompts[0], 1)  # loads the model, so the load time is not measured
    except RuntimeStreamError as exc:
        if exc.code != OUT_OF_MEMORY:
            raise BenchmarkError(exc.code) from None
        reading = probe()
        report.levels.append(
            LevelResult(ordered[0], fits=False, peak_vram_gb=None if reading is None else round(reading[1], 2))
        )
        return report

    for level in ordered:
        say(f"concurrency {level}")
        result, code = await _run_level(adapter, model, level, prompts, limit, probe)
        if result is None:
            report.skipped.append({"concurrency": level, "code": code})
            continue
        report.levels.append(result)
        if not result.fits:
            break
    if not report.levels:
        raise BenchmarkError(report.skipped[0]["code"] if report.skipped else "no_result")
    return report
