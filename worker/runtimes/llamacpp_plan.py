"""Load plan of a llama.cpp model: the context size and the slots that fit the video memory.

The figures come from the GGUF header when it can be read (layers, embedding size, KV heads, context length) and from
the file size otherwise. The choice is made by ``cli.vram_planner.choose_context``, so the rule is the same one the
rest of the Worker uses.

Documented estimates:

* weights: the size of the GGUF file (the whole file is loaded on the GPU, ``--n-gpu-layers 999``);
* KV cache per token (header read): the layers that have a KV cache times their KV heads times
  ``key_length * bytes_k + value_length * bytes_v``. The bytes per element follow ``cache_type_k`` and ``cache_type_v``
  (f16 = 2, q8_0 = 34/32, q4_0 = 18/32). A dense model (Llama, Qwen2, Qwen3) has a cache in every layer. A hybrid model
  (``<arch>.full_attention_interval`` N) has one only in every Nth layer, and a per-layer ``head_count_kv`` list may
  switch layers off with a 0. Without a header the estimate is ``weights / 4096`` bytes per token, which is about what a
  7B-8B model with grouped attention needs and errs on the larger side for smaller models;
* recurrent state: the linear-attention layers of a hybrid model keep a fixed state per slot that does not grow with the
  context (``GgufInfo.recurrent_state_bytes``: from the ``<arch>.ssm.*`` keys, or a conservative estimate without them);
* overhead: 512 MiB of compute buffers, 3 % of the weights, ``ubatch * n_embd * 32`` bytes for the activations of a
  micro-batch (``--ubatch-size``, 512 by default), and the recurrent state of every slot.
``llama-server --ctx-size`` is the total over the parallel slots, so the plan holds the total and each request gets
``context // parallel`` tokens. The Gateway ceiling applies to the per-slot context.
"""
from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Optional

from cli.vram_planner import INSUFFICIENT_VRAM, ModelFigures, choose_context

from .gguf_meta import CACHE_ELEMENT_BYTES, GgufError, GgufInfo, read_gguf_file
from .llamacpp import LlamaLoadPlan

MIB = 1024 * 1024
FIXED_OVERHEAD_BYTES = 512 * MIB
OVERHEAD_FRACTION = 0.03
FALLBACK_KV_DIVISOR = 4096  # bytes of KV per token = weights / this, when the header cannot be read
UBATCH_BYTES_PER_EMBD = 32  # activation bytes per micro-batch token per embedding unit
DEFAULT_UBATCH = 512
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


def model_figures(
    path: str, *, slots: int = 1, cache_type_k: str = "f16", cache_type_v: str = "f16", ubatch: int = DEFAULT_UBATCH
) -> tuple[ModelFigures, Optional[GgufInfo]]:
    weights = Path(path).stat().st_size
    overhead = FIXED_OVERHEAD_BYTES + int(weights * OVERHEAD_FRACTION)
    try:
        info: Optional[GgufInfo] = read_gguf_file(path)
    except (GgufError, OSError):
        info = None
    if info is None:
        return ModelFigures(weights=weights, kv_per_token=max(1, weights // FALLBACK_KV_DIVISOR), overhead=overhead), None
    bytes_k = CACHE_ELEMENT_BYTES.get(cache_type_k, 2.0)  # an unknown type counts as f16, the largest
    bytes_v = CACHE_ELEMENT_BYTES.get(cache_type_v, 2.0)
    overhead += max(1, int(ubatch)) * info.n_embd * UBATCH_BYTES_PER_EMBD + info.recurrent_state_bytes() * max(1, int(slots))
    return ModelFigures(weights=weights, kv_per_token=info.kv_bytes_per_token(bytes_k, bytes_v), overhead=overhead), info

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
    cache_type_k: str = "f16",
    cache_type_v: str = "f16",
) -> PlannedModel:
    """``LlamaLoadPlan(model_path, context, parallel)`` for the largest context that fits ``budget_bytes``.

    ``budget_bytes`` is the video memory the Worker may use now and ``loaded_bytes`` what other loaded models hold
    inside it. ``cache_type_k`` and ``cache_type_v`` are the KV cache types of the model profile. Raises ``PlanError`` when even the smallest context does not fit.
    """
    slots = max(1, int(slots))
    figures, info = model_figures(model_path, slots=slots, cache_type_k=cache_type_k, cache_type_v=cache_type_v)
    per_slot = context_candidates(info.context_length if info else None, int(ceiling), int(min_context))
    chosen_total = choose_context(budget_bytes, loaded_bytes, figures, 1, [c * slots for c in per_slot])
    if chosen_total is None:
        raise PlanError()
    return PlannedModel(LlamaLoadPlan(model_path, chosen_total, slots), chosen_total // slots, figures, info is not None)
