"""Benchmark of a GGUF model served by the llama.cpp runtime of this Worker.
The Worker starts a ``llama-server`` for the installed file, with the context the planner picks for the video memory
free now, runs the common benchmark against it through the runtime contract and stops the process. Nothing is
downloaded here: only a model the Worker installed itself (or one a push or an allocation installed) is measured.
"""
from __future__ import annotations
import asyncio
from pathlib import Path
from typing import Any, Callable, Optional
from runtimes.base import RuntimeStreamError
from runtimes.llamacpp import LlamaCppAdapter
from runtimes.llamacpp_plan import PlanError, build_load_plan
from .benchmark import BenchmarkError, BenchmarkReport, run_benchmark
from .system_info import gpu_memory_gb
from .vram_planner import vram_budget
_GIB = 1024**3
def llamacpp_target(root: Path, model: str, factory: Callable[[Path], Any] = LlamaCppAdapter) -> Optional[Any]:
    """The llama.cpp adapter when ``model`` is an installed GGUF model and ``llama-server`` is on this machine, else ``None``.
    ``model`` is the reference the inventory lists (``hf.co/<owner>/<repo>[:file]``) or the bare file name.
    """
    adapter = factory(root)
    if adapter.executable() is None or adapter.model_path(model) is None:
        return None
    return adapter
async def run_llamacpp_benchmark(
    adapter: Any,
    model: str,
    settings: Any,
    *,
    levels: tuple[int, ...],
    prompt_count: Optional[int] = None,
    max_tokens: Optional[int] = None,
    progress: Optional[Callable[[str], None]] = None,
    probe: Callable[[], Optional[tuple[float, float]]] = gpu_memory_gb,
) -> BenchmarkReport:
    path = adapter.model_path(model)
    if path is None:
        raise BenchmarkError("model_not_available")
    reading = await asyncio.to_thread(probe)
    free = 0 if reading is None else int(reading[1] * _GIB)
    budget = vram_budget(free, settings.safety.safety_free_bytes)
    slots = max(1, min(64, max(levels)))  # one slot per request of the highest level, so the levels are not queued
    try:
        planned = await asyncio.to_thread(lambda: build_load_plan(path, budget_bytes=budget, slots=slots))
    except PlanError as exc:
        raise BenchmarkError(exc.code) from None
    adapter.set_plan(model, planned.plan)
    try:
        await adapter.load(model, None)
    except RuntimeStreamError as exc:
        raise BenchmarkError(exc.code) from None
    except (RuntimeError, OSError):
        raise BenchmarkError("runtime_start_failed") from None
    try:
        return await run_benchmark(
            adapter, model, levels=levels, prompt_count=prompt_count, max_tokens=max_tokens, progress=progress, probe=probe
        )
    finally:
        await adapter.stop()
