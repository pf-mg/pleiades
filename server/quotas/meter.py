"""Turns a finished request into a usage row and the weighted tokens shown in ``usage.pleiades``.

``open`` is called when the request starts and reads the multiplier then, so an administrator who changes a
multiplier while a request runs affects only the next requests. ``close`` is called when the
worker reports the real token counts. It finds the owner of the worker that ran the job,
computes the weight, stores the row and returns the weighted tokens. A failure to store is logged and does not fail
a request that already has its answer.

The module does not import the gateway. ``set_active_meter`` follows the pattern of ``set_active_broker``.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Awaitable, Callable, Optional

from server.quotas.ledger import UsageLedger, UsageRecord
from server.quotas.weights import is_local, weight, weighted_tokens

logger = logging.getLogger(__name__)

MultiplierLookup = Callable[[str], Awaitable[float]]
OwnerLookup = Callable[[str], Awaitable[Optional[str]]]


@dataclass(frozen=True)
class Ticket:
    requested_model: str
    model: str
    multiplier: float


class UsageMeter:
    def __init__(
        self,
        ledger: UsageLedger,
        multiplier_of: MultiplierLookup,
        owner_of: OwnerLookup,
        clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
    ) -> None:
        self._ledger = ledger
        self._multiplier_of = multiplier_of
        self._owner_of = owner_of
        self._clock = clock

    async def open(self, requested_model: str, model: str) -> Ticket:
        return Ticket(requested_model, model, await self._multiplier_of(model))

    async def close(
        self,
        ticket: Ticket,
        email: str,
        worker_id: Optional[str],
        input_tokens: int,
        output_tokens: int,
        user_id: Optional[str] = None,
    ) -> float:
        # `user_id` is the quota subject; `email` is only the label stored with the row. Until the callers pass
        # `user_id` (tasks 7 and 9) a request without one is not local and is not recorded: there is no e-mail
        # fallback.
        owner = await self._owner_of(worker_id) if worker_id else None
        applied = weight(user_id, ticket.requested_model, owner, ticket.multiplier)
        weighted = weighted_tokens(input_tokens, output_tokens, applied)
        if not user_id:
            logger.error("usage of %s has no user_id and was not recorded", ticket.model)
            return weighted
        record = UsageRecord(
            user_id=user_id,
            email=email,
            model=ticket.model,
            requested_model=ticket.requested_model,
            input_tokens=input_tokens,
            output_tokens=output_tokens,
            weight=applied,
            at=self._clock(),
            worker_id=worker_id,
            local=is_local(user_id, ticket.requested_model, owner),
        )
        try:
            await self._ledger.record(record)
        except Exception:  # noqa: BLE001 - the answer is already produced
            logger.exception("usage of %s could not be recorded", ticket.model)
        return weighted


class PostgresWorkerOwners:
    """``owner_email`` of a worker, read from ``pleiades.workers``."""

    def __init__(self, database_url: str) -> None:
        from sqlalchemy import create_engine  # noqa: PLC0415

        from server.database import sqlalchemy_url  # noqa: PLC0415

        self._engine = create_engine(sqlalchemy_url(database_url), pool_pre_ping=True, pool_size=1, max_overflow=0)

    async def __call__(self, worker_id: str) -> Optional[str]:
        return await asyncio.to_thread(self._owner, worker_id)

    def _owner(self, worker_id: str) -> Optional[str]:
        from sqlalchemy import text  # noqa: PLC0415

        with self._engine.connect() as conn:
            row = conn.execute(
                text('SELECT owner_email FROM "pleiades"."workers" WHERE id = :id'), {"id": worker_id}
            ).first()
        return (row.owner_email or None) if row is not None else None


MAX_PENDING = 10_000
_pending: dict[str, float] = {}


def remember_weighted(call_id: Optional[str], weighted: float) -> None:
    """Keep the weighted tokens of a streaming call until the stream hook adds them to the final usage chunk."""
    if not call_id:
        return
    _pending[call_id] = weighted
    while len(_pending) > MAX_PENDING:
        del _pending[next(iter(_pending))]


def peek_weighted(call_id: Optional[str]) -> Optional[float]:
    return _pending.get(call_id) if call_id else None


def forget_weighted(call_id: Optional[str]) -> None:
    if call_id:
        _pending.pop(call_id, None)


_active: Optional[UsageMeter] = None


def set_active_meter(meter: Optional[UsageMeter]) -> None:
    global _active
    _active = meter


def active_meter() -> Optional[UsageMeter]:
    return _active
