"""Housekeeping of quota reservations, run by the gateway.

* At start, every ``held`` reservation created before this process started is released: the process that held it is
  gone, so nothing will settle it.
* Every 60 s, ``held`` reservations past their expiry are marked ``expired`` and rows that ended more than 7 days ago
  are deleted.

Follows ``PayloadPurger.run``: a failure is logged and the loop goes on. The module does not import the gateway.
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from typing import Callable, NamedTuple, Optional

from server.quotas.reservations import ReservationStore

logger = logging.getLogger(__name__)

SWEEP_INTERVAL_SECONDS = 60.0


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


class SweepResult(NamedTuple):
    expired: int
    purged: int


class ReservationSweeper:
    def __init__(
        self,
        store: ReservationStore,
        *,
        started_at: Optional[datetime] = None,
        clock: Callable[[], datetime] = _utcnow,
    ) -> None:
        self._store = store
        self._clock = clock
        self.started_at = started_at or clock()

    async def release_startup(self) -> int:
        """Release every ``held`` reservation created before this process started."""
        return await self._store.release_all_held(self.started_at, self._clock())

    async def sweep(self, now: Optional[datetime] = None) -> SweepResult:
        now = now or self._clock()
        expired = await self._store.sweep_expired(now)
        purged = await self._store.purge_old(now)
        return SweepResult(expired, purged)

    async def run(self, interval: float = SWEEP_INTERVAL_SECONDS) -> None:
        """Release at start, then sweep every ``interval`` seconds until cancelled."""
        try:
            released = await self.release_startup()
            if released:
                logger.info("released %d reservations held by a previous process", released)
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - the sweep still expires them by TTL
            logger.exception("startup release of reservations failed")
        while True:
            try:
                result = await self.sweep()
                if result.expired or result.purged:
                    logger.info("expired %d reservations and purged %d", result.expired, result.purged)
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001
                logger.exception("reservation sweep failed")
            await asyncio.sleep(interval)
