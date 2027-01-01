"""Worker safety settings (spec distributed-inference-workers, Requirements 5.8, 5.10, 5.11). Pure, no I/O.

The Worker reads these settings from environment variables (which win) or the Worker settings file
(``worker.json``), then the Gateway ``policy.safety`` object overrides them field by field (the Gateway value wins).
A value outside its range is logged and replaced by the lower-priority value, ending in the default. Nothing here
raises: a bad setting must never stop the Worker.

The ranges are the ones of ``server/workers/safety.py``.
"""
from __future__ import annotations

import logging
import math
import os
from dataclasses import dataclass, replace
from typing import Any, Mapping, Optional

logger = logging.getLogger(__name__)

GIB = 1024**3


@dataclass(frozen=True)
class _Field:
    attr: str
    env: str  # Worker environment variable
    key: str  # Worker settings file key
    policy_key: str  # key of the Gateway ``policy.safety`` object
    low: float
    high: float
    whole: bool = False


FIELDS: tuple[_Field, ...] = (
    _Field("free_vram_safety_gb", "PLEIADES_WORKER_VRAM_SAFETY_GB", "vram_safety_gb", "free_vram_safety_gb", 0.1, 64),
    _Field("free_vram_recovery_gb", "PLEIADES_WORKER_VRAM_RECOVERY_GB", "vram_recovery_gb", "free_vram_recovery_gb", 0.1, 64),
    _Field("recovery_readings", "PLEIADES_WORKER_RECOVERY_READINGS", "recovery_readings", "recovery_readings", 1, 20, True),
    _Field("poll_seconds", "PLEIADES_WORKER_SAFETY_POLL_SECONDS", "safety_poll_seconds", "safety_poll_s", 1, 300),
    _Field("thermal_limit_c", "PLEIADES_WORKER_THERMAL_LIMIT_C", "thermal_limit_c", "thermal_limit_c", 50, 110),
    _Field("thermal_resume_margin_c", "PLEIADES_WORKER_THERMAL_RESUME_MARGIN_C", "thermal_resume_margin_c", "resume_margin_c", 0, 40),
)


@dataclass(frozen=True)
class SafetySettings:
    """Thresholds of the safety loop. Free video memory is in GiB, temperatures in Celsius."""

    free_vram_safety_gb: float = 0.5  # below this much free video memory the Worker is ``degraded``
    free_vram_recovery_gb: float = 1.0  # at or above this, for ``recovery_readings`` readings, it is ``ok`` again
    recovery_readings: int = 3
    poll_seconds: float = 5.0
    thermal_limit_c: float = 85.0  # above this GPU temperature the Worker is ``degraded``
    thermal_resume_margin_c: float = 5.0  # it recovers at ``thermal_limit_c`` minus this margin or lower

    @property
    def safety_free_bytes(self) -> int:
        return int(self.free_vram_safety_gb * GIB)

    @property
    def recovery_free_bytes(self) -> int:
        return int(self.free_vram_recovery_gb * GIB)

    @classmethod
    def from_sources(cls, config: Optional[Mapping[str, Any]] = None, env: Optional[Mapping[str, str]] = None) -> "SafetySettings":
        """Environment over settings file over defaults. An invalid value is logged and skipped."""
        env = os.environ if env is None else env
        config = config or {}
        base = cls()
        for field in FIELDS:
            for source, name, raw in (("environment", field.env, env.get(field.env)), ("settings file", field.key, config.get(field.key))):
                if raw is None or (isinstance(raw, str) and raw.strip() == ""):
                    continue
                value = _check(raw, field)
                if value is None:
                    logger.warning("safety setting %s from the %s is invalid (%r): ignored", name, source, raw)
                    continue
                base = replace(base, **{field.attr: value})
                break
        return base._consistent("local settings")

    def with_policy(self, policy: Any) -> "SafetySettings":
        """Apply the Gateway ``policy.safety`` object. Invalid fields are logged and keep the current value."""
        if policy is None:
            return self
        if not isinstance(policy, Mapping):
            logger.warning("policy.safety is not an object: ignored")
            return self
        merged = self
        for field in FIELDS:
            if field.policy_key not in policy:
                continue
            value = _check(policy[field.policy_key], field)
            if value is None:
                logger.warning("policy.safety.%s is invalid (%r): the local value stays", field.policy_key, policy[field.policy_key])
                continue
            merged = replace(merged, **{field.attr: value})
        return merged._consistent("the Gateway policy", fallback=self)

    def _consistent(self, origin: str, fallback: Optional["SafetySettings"] = None) -> "SafetySettings":
        """The recovery threshold must be higher than the safety threshold; otherwise use ``fallback`` or the defaults."""
        if self.free_vram_recovery_gb > self.free_vram_safety_gb:
            return self
        logger.warning("safety thresholds from %s are inconsistent (recovery must be above safety): using %s",
                       origin, "the local values" if fallback else "the defaults")
        if fallback is not None:
            return fallback
        defaults = SafetySettings()
        return replace(self, free_vram_safety_gb=defaults.free_vram_safety_gb, free_vram_recovery_gb=defaults.free_vram_recovery_gb)


def _check(raw: Any, field: _Field) -> Optional[float]:
    """The value in range, or ``None``. Booleans and NaN are refused."""
    if isinstance(raw, bool):
        return None
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return None
    if not math.isfinite(value) or not field.low <= value <= field.high:
        return None
    if field.whole:
        if value != int(value):
            return None
        return int(value)  # type: ignore[return-value]
    return value
