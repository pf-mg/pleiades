"""GPU-only planning for the Ollama runtime (pure functions, no I/O).

* ``plan_load`` decides which idle models to unload so the next model fits in VRAM beside the ones that stay
. A busy model is never unloaded.
* ``residency`` and ``is_offloaded`` read the ``size`` and ``size_vram`` values of Ollama ``/api/ps``
.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Collection, Mapping


@dataclass(frozen=True)
class Plan:
    """``unload``: idle models to unload, in order. ``wait``: only busy models stand in the way."""

    unload: tuple[str, ...]
    wait: bool


def plan_load(
    target: str,
    loaded: Mapping[str, float],
    busy: Collection[str],
    required_gb: float,
    usable_gb: float,
) -> Plan:
    """Plan the unloads needed before loading ``target``.

    ``loaded`` maps each model currently in memory to its size in GB. ``required_gb`` is the VRAM ``target``
    needs and ``usable_gb`` the VRAM the worker may use. Idle models other than ``target`` are unloaded largest
    first (ties by name) until the rest plus ``target`` fit. ``target`` is not counted as resident, because its
    own memory is reused. If unloading every idle model is still not enough, nothing is unloaded and ``wait``
    is true: the job waits for a busy model to end.
    """
    busy_set = set(busy)
    others = {name: size for name, size in loaded.items() if name != target}
    used = sum(others.values())
    if used + required_gb <= usable_gb:
        return Plan(unload=(), wait=False)

    idle = sorted(
        (name for name in others if name not in busy_set),
        key=lambda name: (-others[name], name),
    )
    unload: list[str] = []
    for name in idle:
        unload.append(name)
        used -= others[name]
        if used + required_gb <= usable_gb:
            return Plan(unload=tuple(unload), wait=False)
    return Plan(unload=(), wait=True)


def reported_free_gb(smi_free: float, total: float, resident_vram: float) -> float:
    """Free VRAM to report to the gateway: ``smi_free`` plus the VRAM of Resident_Models, never above ``total``.

    ``resident_vram`` must count only models that are in the allocation, so memory held by a foreign model or
    by other GPU programs keeps lowering the reported value.
    """
    return min(total, smi_free + max(0.0, resident_vram))


def effective_usable_gb(gateway_usable: float, smi_free: float, loaded_vram_total: float) -> float:
    """VRAM ``plan_load`` may use: the lower of the gateway figure and ``smi_free`` plus all loaded VRAM."""
    return min(gateway_usable, smi_free + max(0.0, loaded_vram_total))


def residency(size: float, size_vram: float) -> float:
    """Share of the model that sits in VRAM, between 0 and 1. A model with no size counts as 0."""
    if size <= 0:
        return 0.0
    return min(1.0, max(0.0, size_vram / size))


def is_offloaded(size: float, size_vram: float) -> bool:
    """True when part of the model lives outside VRAM (``size_vram < size``)."""
    return size_vram < size
