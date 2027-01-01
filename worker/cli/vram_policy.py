"""VRAM policies (pure, no I/O): residency, foreign models and the safety state machine.

* Residency: an allocated model stays loaded, with no unload for idleness. It is unloaded only when it leaves
  the allocation or when the runtime reports bytes outside video memory (reported as ``offloaded``).
* Foreign models: a model the Worker did not load is unloaded only when the owner enabled it and the
  configured idle period has passed.
* Safety: ``ok``, ``degraded`` and ``cooldown`` states with hysteresis on the free video memory.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Collection, Literal, Optional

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
    return to ``ok``. ``thermal_limit_c`` (``None``: no thermal rule) degrades the machine when a GPU temperature
    is above it, and ``thermal_resume_margin_c`` is the hysteresis: a temperature above
    ``thermal_limit_c - thermal_resume_margin_c`` gives no progress toward recovery.
    """

    safety_free_bytes: int
    recovery_free_bytes: int
    recovery_readings: int = 3
    thermal_limit_c: Optional[float] = None
    thermal_resume_margin_c: float = 5.0

    def __post_init__(self) -> None:
        if self.recovery_free_bytes <= self.safety_free_bytes:
            raise ValueError("recovery threshold must be higher than the safety threshold")
        if self.recovery_readings < 1:
            raise ValueError("recovery_readings must be at least 1")
        if self.thermal_resume_margin_c < 0:
            raise ValueError("thermal_resume_margin_c must not be negative")

    @property
    def thermal_resume_c(self) -> Optional[float]:
        """Highest temperature that counts as recovered, or ``None`` without a thermal rule."""
        if self.thermal_limit_c is None:
            return None
        return self.thermal_limit_c - self.thermal_resume_margin_c


@dataclass(frozen=True)
class SafetyMachine:
    """Immutable safety state. ``observe`` returns the next state.

    ``cause`` is ``thermal`` when the last degradation came from the temperature, else ``vram``.
    """

    config: SafetyConfig
    state: SafetyState = "ok"
    good_readings: int = 0
    cause: Literal["vram", "thermal"] = "vram"

    def observe(self, free_bytes: int, temperature_c: Optional[float] = None) -> "SafetyMachine":
        """One reading. ``temperature_c`` is the hottest GPU, or ``None`` when it cannot be read (thermal rule skipped)."""
        cfg = self.config
        limit, resume = cfg.thermal_limit_c, cfg.thermal_resume_c
        hot = limit is not None and temperature_c is not None and temperature_c > limit
        if hot:
            return SafetyMachine(cfg, "degraded", 0, "thermal")
        if free_bytes < cfg.safety_free_bytes:
            return SafetyMachine(cfg, "degraded", 0, "vram")
        if self.state == "ok":
            return self
        warm = resume is not None and temperature_c is not None and temperature_c > resume
        if free_bytes < cfg.recovery_free_bytes or warm:
            # Inside a hysteresis band: no progress toward recovery.
            return SafetyMachine(cfg, self.state, 0, self.cause)
        good = self.good_readings + 1
        if good >= cfg.recovery_readings:
            return SafetyMachine(cfg, "ok", 0, "vram")
        return SafetyMachine(cfg, "cooldown", good, self.cause)

    @property
    def accepts_jobs(self) -> bool:
        return self.state == "ok"
