"""GPU-only execution rules for the Worker (pure, no I/O). Requirements 4.1 to 4.4.

``agent.py`` calls these functions to decide:
* whether the Worker serves at all (``serving_decision``): without a readable NVIDIA GPU it connects but
  serves no model and reports ``no_gpu``;
* what to do with a model the runtime reports as loaded (``loaded_model_action``): bytes outside video memory
  mean unload and report ``unavailable`` with ``offloaded``;
* whether Llama_Server arguments allow CPU fallback (``assert_gpu_only_args``).
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Sequence

from .vram_policy import OFFLOADED_REASON, decide_residency

NO_GPU_REASON = "no_gpu"
_FORBIDDEN_OPTIONS = frozenset({"--cpu-moe", "--n-cpu-moe", "--no-gpu", "--cpu-offload", "--mlock-cpu"})
_ALL_LAYERS_MIN = 999


@dataclass(frozen=True)
class ServingDecision:
    """``serve`` is false when no model may be served; ``reason`` is then ``no_gpu``."""

    serve: bool
    reason: str | None = None


@dataclass(frozen=True)
class LoadedModelAction:
    """``unload`` is true when the Worker must unload the model.

    ``unavailable_reason`` is ``offloaded`` when the model must be reported ``unavailable``.
    """

    unload: bool
    unavailable_reason: str | None = None


def serving_decision(gpu_readable: bool) -> ServingDecision:
    """The Worker serves models only when it can read an NVIDIA GPU."""
    if gpu_readable:
        return ServingDecision(True)
    return ServingDecision(False, NO_GPU_REASON)


def served_models(models: Sequence[str], gpu_readable: bool) -> list[str]:
    """Models the Worker may offer: none without a readable GPU."""
    return list(models) if serving_decision(gpu_readable).serve else []


def loaded_model_action(allocated: bool, size: float, size_vram: float) -> LoadedModelAction:
    """Unload and report ``offloaded`` when any part of a loaded model sits outside video memory."""
    decision = decide_residency(allocated, size, size_vram)
    if decision.unavailable_reason == OFFLOADED_REASON:
        return LoadedModelAction(True, OFFLOADED_REASON)
    return LoadedModelAction(decision.unload)


def fits_fully_in_vram(size: float, size_vram: float) -> bool:
    """True only when all the weights and context are in video memory."""
    return size > 0 and size_vram >= size


def assert_gpu_only_args(args: Sequence[str]) -> None:
    """Raise ``ValueError`` unless the arguments put all layers on the GPU with no CPU option."""
    items = list(args)
    for item in items:
        if item.split("=", 1)[0] in _FORBIDDEN_OPTIONS:
            raise ValueError("CPU placement option is not allowed")
    layers: str | None = None
    for index, item in enumerate(items):
        if item in ("--n-gpu-layers", "-ngl") and index + 1 < len(items):
            layers = items[index + 1]
        elif item.startswith("--n-gpu-layers="):
            layers = item.split("=", 1)[1]
    if layers is None:
        raise ValueError("all layers must be placed on the GPU")
    if layers in ("all", "auto"):
        if layers == "auto":
            raise ValueError("all layers must be placed on the GPU")
        return
    try:
        count = int(layers)
    except ValueError:
        raise ValueError("all layers must be placed on the GPU") from None
    if count < _ALL_LAYERS_MIN:
        raise ValueError("all layers must be placed on the GPU")
