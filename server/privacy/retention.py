"""Retention of request content (Requirement 16.3).

``pleiades.jobs.payload`` holds the prompt and ``pleiades.job_checkpoints`` holds partial answers.
``purge(now)`` clears both for every job that finished more than the TTL ago. A job that has not
finished is never touched, because the scheduler still needs its payload and checkpoints.
The module does not import the gateway, so it can be tested alone.
"""

from __future__ import annotations

import asyncio
import logging
import os
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Callable, Mapping, Optional

logger = logging.getLogger(__name__)

DEFAULT_TTL_HOURS = 24.0
PURGE_INTERVAL_SECONDS = 3600.0


def payload_ttl_hours(env: Optional[Mapping[str, str]] = None) -> float:
    """``PLEIADES_PAYLOAD_TTL_HOURS``. A missing, invalid or negative value gives the default."""
    env = os.environ if env is None else env
    raw = (env.get("PLEIADES_PAYLOAD_TTL_HOURS") or "").strip()
    if not raw:
        return DEFAULT_TTL_HOURS
    try:
        value = float(raw)
    except ValueError:
        return DEFAULT_TTL_HOURS
    return value if value >= 0 else DEFAULT_TTL_HOURS


@dataclass(frozen=True)
class PurgeResult:
    payloads: int
    checkpoints: int


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class PayloadPurger:
    """Clears payloads and checkpoints of jobs that finished before ``now - ttl``."""

    def __init__(
        self,
        database_url: str,
        ttl_hours: float,
        *,
        clock: Callable[[], datetime] = _utcnow,
    ) -> None:
        from sqlalchemy import create_engine  # noqa: PLC0415

        from server.database import sqlalchemy_url  # noqa: PLC0415

        self._engine = create_engine(sqlalchemy_url(database_url), pool_pre_ping=True, pool_size=1, max_overflow=1)
        self.ttl = timedelta(hours=ttl_hours)
        self._clock = clock

    def dispose(self) -> None:
        self._engine.dispose()

    async def purge(self, now: Optional[datetime] = None) -> PurgeResult:
        return await asyncio.to_thread(self._purge, now or self._clock())

    def _purge(self, now: datetime) -> PurgeResult:
        from sqlalchemy import text  # noqa: PLC0415

        cutoff = now - self.ttl
        with self._engine.begin() as conn:
            checkpoints = conn.execute(
                text(
                    'DELETE FROM "pleiades"."job_checkpoints" WHERE job_id IN '
                    '(SELECT id FROM "pleiades"."jobs" WHERE finished_at IS NOT NULL AND finished_at < :cutoff)'
                ),
                {"cutoff": cutoff},
            ).rowcount
            payloads = conn.execute(
                text(
                    'UPDATE "pleiades"."jobs" SET payload = NULL '
                    "WHERE payload IS NOT NULL AND finished_at IS NOT NULL AND finished_at < :cutoff"
                ),
                {"cutoff": cutoff},
            ).rowcount
        return PurgeResult(payloads, checkpoints)

    async def run(self, interval: float = PURGE_INTERVAL_SECONDS) -> None:
        """Purge every ``interval`` seconds until cancelled."""
        while True:
            try:
                result = await self.purge()
                if result.payloads or result.checkpoints:
                    logger.info("purged %d payloads and %d checkpoints", result.payloads, result.checkpoints)
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001
                logger.exception("payload purge failed")
            await asyncio.sleep(interval)


__all__ = ["PayloadPurger", "PurgeResult", "payload_ttl_hours"]
