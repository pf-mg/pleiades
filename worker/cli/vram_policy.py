"""VRAM policies (pure, no I/O): residency, foreign models and the safety state machine.

* Residency: an allocated model stays loaded, with no unload for idleness. It is unloaded only when it leaves
  the allocation or when the runtime reports bytes outside video memory (reported as ``offloaded``).
* Foreign models: a model the Worker did not load is unloaded only when the owner enabled it and the
  configured idle period has passed.
* Safety: ``ok``, ``degraded`` and ``cooldown`` states with hysteresis on the free video memory.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Collection, Literal

OFFLOADED_REASON = "offloaded"

UnloadReason = Literal["removed_from_allocation", "offloaded"]
SafetyState = Literal["ok", "degraded", "cooldown"]


@dataclass(frozen=True)
class ResidencyDecision:
    """``unload`` is true when the planner must unload. ``reason`` is set only when ``unload`` is true.

    ``unavailable_reason`` is ``offloaded`` when the model must be reported ``unavailable``.
    """

    unload: bool
    reason: UnloadReason | None = None
    unavailable_reason: str | None = None


def decide_residency(
    allocated: bool,
    size: float,
    size_vram: float,
    idle_seconds: float = 0.0,
) -> ResidencyDecision:
    """Decide whether the planner unloads a loaded model.

    ``idle_seconds`` is accepted so callers can pass it, but it never causes an unload. A model with bytes
    outside video memory (``size_vram < size``) is unloaded and reported ``unavailable`` with ``offloaded``,
    whether it is allocated or not. A model outside the allocation is unloaded. Otherwise it stays resident.
    """
    del idle_seconds
    if size_vram < size:
        return ResidencyDecision(True, "offloaded", OFFLOADED_REASON)
    if not allocated:
        return ResidencyDecision(True, "removed_from_allocation")
    return ResidencyDecision(False)


def may_unload_foreign(
    model: str,
    own_loaded: Collection[str],
    owner_unload_enabled: bool,
    idle_seconds: float,
    idle_limit_seconds: float,
) -> bool:
    """True when the Worker may unload ``model``.

    A model in ``own_loaded`` (loaded by the Worker) is never blocked by this policy. A foreign model is
    unloaded only when ``owner_unload_enabled`` is set and ``idle_seconds`` has reached ``idle_limit_seconds``.
    """
    if model in own_loaded:
        return True
    if not owner_unload_enabled:
        return False
    return idle_seconds >= idle_limit_seconds


@dataclass(frozen=True)
class SafetyConfig:
    """``safety_free_bytes`` < ``recovery_free_bytes`` gives the hysteresis band.

    ``recovery_readings`` is the number of consecutive readings at or above the recovery threshold needed to
    return to ``ok``.
    """

    safety_free_bytes: int
    recovery_free_bytes: int
    recovery_readings: int = 3

    def __post_init__(self) -> None:
        if self.recovery_free_bytes <= self.safety_free_bytes:
            raise ValueError("recovery threshold must be higher than the safety threshold")
        if self.recovery_readings < 1:
            raise ValueError("recovery_readings must be at least 1")


@dataclass(frozen=True)
class SafetyMachine:
    """Immutable safety state. ``observe`` returns the next state."""

    config: SafetyConfig
    state: SafetyState = "ok"
    good_readings: int = 0

    def observe(self, free_bytes: int) -> "SafetyMachine":
        cfg = self.config
        if free_bytes < cfg.safety_free_bytes:
            return SafetyMachine(cfg, "degraded", 0)
        if self.state == "ok":
            return self
        if free_bytes < cfg.recovery_free_bytes:
            # Inside the hysteresis band: no progress toward recovery.
            return SafetyMachine(cfg, self.state, 0)
        good = self.good_readings + 1
        if good >= cfg.recovery_readings:
            return SafetyMachine(cfg, "ok", 0)
        return SafetyMachine(cfg, "cooldown", good)

    @property
    def accepts_jobs(self) -> bool:
        return self.state == "ok"
