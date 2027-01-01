"""Load plan of a llama.cpp model: the context size and the slots that fit the video memory.

The figures come from the GGUF header when it can be read (layers, embedding size, KV heads, context length) and from
the file size otherwise. The choice is made by ``cli.vram_planner.choose_context``, so the rule is the same one the
rest of the Worker uses.

Documented estimates:

* weights: the size of the GGUF file (the whole file is loaded on the GPU, ``--n-gpu-layers 999``);
* KV cache per token: ``layers * kv_heads * (key_length + value_length) * 2`` bytes (f16) when the header is read.
  Without a header the estimate is ``weights / 4096`` bytes per token, which is about what a 7B-8B model with grouped
  attention needs and errs on the larger side for smaller models;
* overhead: 512 MiB of compute buffers plus 3 % of the weights.

``llama-server --ctx-size`` is the total over the parallel slots, so the plan holds the total and each request gets
``context // parallel`` tokens. The Gateway ceiling applies to the per-slot context.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from cli.vram_planner import INSUFFICIENT_VRAM, ModelFigures, choose_context

from .gguf_meta import GgufError, GgufInfo, read_gguf_file
from .llamacpp import LlamaLoadPlan

MIB = 1024 * 1024
FIXED_OVERHEAD_BYTES = 512 * MIB
OVERHEAD_FRACTION = 0.03
FALLBACK_KV_DIVISOR = 4096  # bytes of KV per token = weights / this, when the header cannot be read
DEFAULT_CEILING = 131072
DEFAULT_MIN_CONTEXT = 2048


class PlanError(Exception):
    """No context fits. ``code`` is ``insufficient_vram``."""

    def __init__(self, code: str = INSUFFICIENT_VRAM) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class PlannedModel:
    plan: LlamaLoadPlan
    per_slot_context: int
    figures: ModelFigures
    from_header: bool


def model_figures(path: str) -> tuple[ModelFigures, Optional[GgufInfo]]:
    weights = Path(path).stat().st_size
    overhead = FIXED_OVERHEAD_BYTES + int(weights * OVERHEAD_FRACTION)
    try:
        info: Optional[GgufInfo] = read_gguf_file(path)
    except (GgufError, OSError):
        info = None
    kv = info.kv_bytes_per_token() if info is not None else max(1, weights // FALLBACK_KV_DIVISOR)
    return ModelFigures(weights=weights, kv_per_token=kv, overhead=overhead), info


def context_candidates(model_max: Optional[int], ceiling: int, floor: int) -> list[int]:
    """Per-slot contexts to try, largest first: the smaller of the model and the Gateway ceiling, then halves down to ``floor``."""
    top = min(ceiling, model_max) if model_max else ceiling
    if top < floor:
        return [max(1, top)]
    found, value = [], top
    while value >= floor:
        found.append(value)
        value //= 2
    return found


def build_load_plan(
    model_path: str,
    *,
    budget_bytes: int,
    slots: int,
    ceiling: int = DEFAULT_CEILING,
    min_context: int = DEFAULT_MIN_CONTEXT,
    loaded_bytes: tuple[int, ...] = (),
) -> PlannedModel:
    """``LlamaLoadPlan(model_path, context, parallel)`` for the largest context that fits ``budget_bytes``.

    ``budget_bytes`` is the video memory the Worker may use now and ``loaded_bytes`` what other loaded models hold
    inside it. Raises ``PlanError`` when even the smallest context does not fit.
    """
    slots = max(1, int(slots))
    figures, info = model_figures(model_path)
    per_slot = context_candidates(info.context_length if info else None, int(ceiling), int(min_context))
    chosen_total = choose_context(budget_bytes, loaded_bytes, figures, 1, [c * slots for c in per_slot])
    if chosen_total is None:
        raise PlanError()
    return PlannedModel(LlamaLoadPlan(model_path, chosen_total, slots), chosen_total // slots, figures, info is not None)
