"""Runtime-neutral video memory planning (pure functions, no I/O).

The planner knows only byte figures. Each adapter reads the weights, the KV bytes per token and the
overhead from its own source (GGUF header, ``/api/show``) and passes them as ``ModelFigures``.

* ``vram_budget`` is the total video memory of the GPU pool minus the system reserve.
* ``planned_bytes`` is the video memory a model needs for a context size and a number of slots.
* ``fits`` and ``choose_context`` apply the budget, with no limit on the number of loaded models.
* ``admit_request`` rejects a request larger than the loaded context and never truncates it.
* ``next_context_after_failure`` gives the smaller context to try after a failed load.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Iterable, Sequence

CONTEXT_TOO_LARGE = "context_too_large"
INSUFFICIENT_VRAM = "insufficient_vram"


@dataclass(frozen=True)
class ModelFigures:
    """Memory figures of one model, in bytes.

    ``weights``: bytes of the model weights. ``kv_per_token``: KV cache bytes for one token of one slot.
    ``overhead``: fixed bytes for compute buffers and runtime structures.
    """

    weights: int
    kv_per_token: int
    overhead: int = 0


@dataclass(frozen=True)
class Admission:
    """Result of ``admit_request``. ``error`` is ``context_too_large`` when rejected, else ``None``."""

    admitted: bool
    error: str | None = None


def vram_budget(total_bytes: int, reserve_bytes: int) -> int:
    """VRAM the worker may use: ``total_bytes`` minus ``reserve_bytes``, never negative."""
    return max(0, int(total_bytes) - max(0, int(reserve_bytes)))


def planned_bytes(weights: int, kv_per_token: int, context: int, slots: int, overhead: int) -> int:
    """Video memory needed: weights plus overhead plus KV cache for ``context`` tokens in each of ``slots``.

    Negative inputs count as zero, so the result grows monotonically with ``context`` and ``slots``.
    """
    kv = max(0, kv_per_token) * max(0, context) * max(0, slots)
    return max(0, weights) + max(0, overhead) + kv


def fits(budget: int, loaded: Iterable[int], planned: int) -> bool:
    """True when the sizes of the loaded models plus ``planned`` do not exceed ``budget``."""
    return sum(max(0, size) for size in loaded) + max(0, planned) <= budget


def choose_context(
    budget: int,
    loaded: Iterable[int],
    model: ModelFigures,
    slots: int,
    supported: Sequence[int],
) -> int | None:
    """Largest context in ``supported`` that fits beside the loaded models, or ``None`` if none fits."""
    loaded_sizes = list(loaded)
    for context in sorted({c for c in supported if c > 0}, reverse=True):
        planned = planned_bytes(model.weights, model.kv_per_token, context, slots, model.overhead)
        if fits(budget, loaded_sizes, planned):
            return context
    return None


def admit_request(loaded_context: int, request_tokens: int) -> Admission:
    """Admit a request only when it fits the loaded context. A request is never shortened."""
    if request_tokens <= loaded_context:
        return Admission(admitted=True)
    return Admission(admitted=False, error=CONTEXT_TOO_LARGE)


def next_context_after_failure(context: int, floor: int) -> int | None:
    """Context for the next load try after a failure: half of ``context``, or ``None`` below ``floor``."""
    smaller = context // 2
    if smaller < floor or smaller <= 0 or smaller >= context:
        return None
    return smaller
