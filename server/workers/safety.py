"""Worker safety on the Gateway side (spec distributed-inference-workers, Requirements 5.8, 5.10, 5.11).

* ``SafetyConfig`` reads the twelve safety settings from the environment and sends them to every worker in the
  ``safety`` object of ``policy``. A value outside its range stops the start with the name of the setting.
* ``SafetyEventStore`` keeps the ``safety_event`` messages a worker reports in ``pleiades.worker_safety_events``
  (migration 0017), the 200 most recent per worker. An event holds a kind, a model name and numbers, never prompt text.
"""
from __future__ import annotations

import asyncio
import json
import os
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Mapping, Optional, Protocol

from server.config import ConfigError
from server.workers.protocol import SafetyEvent

MAX_EVENTS_PER_WORKER = 200


def _read(env: Mapping[str, str], name: str, default: float, low: float, high: float, *, whole: bool) -> float:
    raw = (env.get(name) or "").strip()
    if raw == "":
        return default
    try:
        value: float = int(raw) if whole else float(raw)
    except ValueError as exc:
        raise ConfigError(f"{name} must be {'an integer' if whole else 'a number'}") from exc
    if value != value or not low <= value <= high:  # NaN fails both checks
        raise ConfigError(f"{name} must be between {low:g} and {high:g}")
    return value


@dataclass(frozen=True)
class SafetyConfig:
    """The settings of the worker safety rules, with the defaults of the design."""

    system_reserve_gb: float = 2.0
    min_context: int = 16384
    context_ceiling: int = 131072
    thermal_limit_c: float = 85.0
    resume_margin_gb: float = 0.5
    resume_margin_c: float = 5.0
    failure_cooldown_s: int = 300
    settle_s: int = 30
    free_vram_safety_gb: float = 0.5  # below this much free video memory a worker is degraded
    free_vram_recovery_gb: float = 1.0  # at or above this, for ``recovery_readings`` readings, it takes jobs again
    recovery_readings: int = 3
    safety_poll_s: int = 5

    def __post_init__(self) -> None:
        if self.free_vram_recovery_gb <= self.free_vram_safety_gb:
            raise ConfigError("PLEIADES_VRAM_RECOVERY_FREE_GB must be above PLEIADES_VRAM_SAFETY_FREE_GB")
        if self.min_context > self.context_ceiling:
            raise ConfigError("PLEIADES_VRAM_MIN_CONTEXT must not be above PLEIADES_CONTEXT_CEILING")

    @classmethod
    def from_env(cls, env: Optional[Mapping[str, str]] = None) -> "SafetyConfig":
        env = os.environ if env is None else env
        d = cls
        return cls(
            system_reserve_gb=_read(env, "PLEIADES_VRAM_SYSTEM_RESERVE_GB", d.system_reserve_gb, 0.5, 64, whole=False),
            min_context=int(_read(env, "PLEIADES_VRAM_MIN_CONTEXT", d.min_context, 512, 1048576, whole=True)),
            context_ceiling=int(_read(env, "PLEIADES_CONTEXT_CEILING", d.context_ceiling, 512, 4194304, whole=True)),
            thermal_limit_c=_read(env, "PLEIADES_GPU_THERMAL_LIMIT_C", d.thermal_limit_c, 50, 110, whole=False),
            resume_margin_gb=_read(env, "PLEIADES_VRAM_RESUME_MARGIN_GB", d.resume_margin_gb, 0, 32, whole=False),
            resume_margin_c=_read(env, "PLEIADES_GPU_RESUME_MARGIN_C", d.resume_margin_c, 0, 40, whole=False),
            failure_cooldown_s=int(_read(env, "PLEIADES_FAILURE_COOLDOWN_SECONDS", d.failure_cooldown_s, 10, 86400, whole=True)),
            settle_s=int(_read(env, "PLEIADES_WORKER_SETTLE_SECONDS", d.settle_s, 0, 3600, whole=True)),
            free_vram_safety_gb=_read(env, "PLEIADES_VRAM_SAFETY_FREE_GB", d.free_vram_safety_gb, 0.1, 64, whole=False),
            free_vram_recovery_gb=_read(env, "PLEIADES_VRAM_RECOVERY_FREE_GB", d.free_vram_recovery_gb, 0.1, 64, whole=False),
            recovery_readings=int(_read(env, "PLEIADES_VRAM_RECOVERY_READINGS", d.recovery_readings, 1, 20, whole=True)),
            safety_poll_s=int(_read(env, "PLEIADES_SAFETY_POLL_SECONDS", d.safety_poll_s, 1, 300, whole=True)),
        )  # fmt: skip

    def policy_object(self) -> dict[str, Any]:
        """The flat ``safety`` object of the ``policy`` message."""
        return {
            "system_reserve_gb": self.system_reserve_gb,
            "min_context": self.min_context,
            "context_ceiling": self.context_ceiling,
            "thermal_limit_c": self.thermal_limit_c,
            "resume_margin_gb": self.resume_margin_gb,
            "resume_margin_c": self.resume_margin_c,
            "failure_cooldown_s": self.failure_cooldown_s,
            "settle_s": self.settle_s,
            "free_vram_safety_gb": self.free_vram_safety_gb,
            "free_vram_recovery_gb": self.free_vram_recovery_gb,
            "recovery_readings": self.recovery_readings,
            "safety_poll_s": self.safety_poll_s,
        }


class SafetyEventStore(Protocol):
    async def record(self, worker_id: str, event: SafetyEvent, now: datetime) -> None:
        """Store one event and keep only the most recent ``MAX_EVENTS_PER_WORKER`` of the worker."""
        ...


class MemorySafetyEventStore:
    """In-process store, for tests. ``events`` maps a worker id to its events, oldest first."""

    def __init__(self) -> None:
        self.events: dict[str, list[tuple[datetime, SafetyEvent]]] = {}

    async def record(self, worker_id: str, event: SafetyEvent, now: datetime) -> None:
        rows = self.events.setdefault(worker_id, [])
        rows.append((now, event))
        del rows[: max(0, len(rows) - MAX_EVENTS_PER_WORKER)]


class PostgresSafetyEventStore:
    """``SafetyEventStore`` on PostgreSQL through SQLAlchemy, run in a worker thread."""

    def __init__(self, database_url: str) -> None:
        from sqlalchemy import create_engine  # noqa: PLC0415

        from server.database import sqlalchemy_url  # noqa: PLC0415

        self._engine = create_engine(sqlalchemy_url(database_url), pool_pre_ping=True, pool_size=1, max_overflow=0)

    async def record(self, worker_id: str, event: SafetyEvent, now: datetime) -> None:
        await asyncio.to_thread(self._record, worker_id, event, now)

    def _record(self, worker_id: str, event: SafetyEvent, now: datetime) -> None:
        from sqlalchemy import text  # noqa: PLC0415

        with self._engine.begin() as conn:
            conn.execute(
                text(
                    'INSERT INTO "pleiades"."worker_safety_events" (worker_id, kind, model, detail, created_at) '
                    "VALUES (:id, :kind, :model, CAST(:detail AS jsonb), :now)"
                ),
                {
                    "id": worker_id,
                    "kind": event.kind,
                    "model": event.model,
                    "detail": json.dumps(dict(event.detail), default=str),
                    "now": now if now.tzinfo else now.replace(tzinfo=timezone.utc),
                },
            )
            conn.execute(
                text(
                    'DELETE FROM "pleiades"."worker_safety_events" WHERE worker_id = :id AND id NOT IN ('
                    'SELECT id FROM "pleiades"."worker_safety_events" WHERE worker_id = :id '
                    "ORDER BY created_at DESC, id DESC LIMIT :keep)"
                ),
                {"id": worker_id, "keep": MAX_EVENTS_PER_WORKER},
            )


__all__ = [
    "MAX_EVENTS_PER_WORKER",
    "MemorySafetyEventStore",
    "PostgresSafetyEventStore",
    "SafetyConfig",
    "SafetyEventStore",
]
