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
from server.quotas.reservations import ReservationStore, output_estimate_from_bytes, partial_charge
from server.quotas.weights import is_local, weight, weighted_tokens

logger = logging.getLogger(__name__)

MultiplierLookup = Callable[[str], Awaitable[float]]
OwnerLookup = Callable[[str], Awaitable[Optional[str]]]


@dataclass(frozen=True)
class Ticket:
    requested_model: str
    model: str
    multiplier: float
    reservation_id: Optional[int] = None
    prompt_estimate: int = 0


class UsageMeter:
    def __init__(
        self,
        ledger: UsageLedger,
        multiplier_of: MultiplierLookup,
        owner_of: OwnerLookup,
        clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
        reservations: Optional[ReservationStore] = None,
    ) -> None:
        self._ledger = ledger
        self._multiplier_of = multiplier_of
        self._owner_of = owner_of
        self._clock = clock
        self._reservations = reservations

    async def open(
        self, requested_model: str, model: str, reservation_id: Optional[int] = None, prompt_estimate: int = 0
    ) -> Ticket:
        """``reservation_id`` is the one admission wrote to the request metadata; ``prompt_estimate`` prices a partial close."""
        return Ticket(requested_model, model, await self._multiplier_of(model), reservation_id, prompt_estimate)

    async def close(
        self,
        ticket: Ticket,
        email: str,
        worker_id: Optional[str],
        input_tokens: int,
        output_tokens: int,
        user_id: Optional[str] = None,
        text_bytes: int = 0,
        reasoning_bytes: int = 0,
        backend_instance_id: Optional[str] = None,
        audio_seconds: Optional[float] = None,
    ) -> float:
        # `user_id` is the quota subject; `email` is only the label stored with the row. A request without one is
        # not local and is not recorded: there is no e-mail fallback.
        # When the supplier reports no output tokens, estimate them from the bytes of the answer plus the reasoning.
        # Reported tokens already include reasoning and are used as they are.
        if output_tokens <= 0 and (text_bytes > 0 or reasoning_bytes > 0):
            output_tokens = output_estimate_from_bytes(text_bytes, reasoning_bytes)
        owner = await self._owner_of(worker_id) if worker_id else None
        applied = weight(user_id, ticket.requested_model, owner, ticket.multiplier)
        weighted = weighted_tokens(input_tokens, output_tokens, applied)
        if not user_id:
            logger.error("usage of %s has no user_id and was not recorded", ticket.model)
            return weighted
        record = self._record(ticket, user_id, email, worker_id, owner, applied, input_tokens, output_tokens, False, backend_instance_id, audio_seconds)
        await self._store(ticket, record, partial=False)
        return weighted

    async def partial_close(
        self,
        ticket: Ticket,
        email: str,
        worker_id: Optional[str],
        text_bytes_received: int,
        user_id: Optional[str] = None,
        backend_instance_id: Optional[str] = None,
    ) -> float:
        """Charge a cancelled or timed-out request that already produced output: Partial_Charge, row with ``partial``."""
        owner = await self._owner_of(worker_id) if worker_id else None
        applied = weight(user_id, ticket.requested_model, owner, ticket.multiplier)
        charge = partial_charge(ticket.prompt_estimate, text_bytes_received, applied)
        if not user_id:
            logger.error("partial usage of %s has no user_id and was not recorded", ticket.model)
            return charge
        output_estimate = output_estimate_from_bytes(text_bytes_received)
        record = self._record(
            ticket,
            user_id,
            email,
            worker_id,
            owner,
            applied,
            max(ticket.prompt_estimate, 0),
            output_estimate,
            True,
            backend_instance_id,
        )
        await self._store(ticket, record, partial=True)
        return charge

    async def release(self, ticket: Ticket) -> bool:
        """Give the reservation back without a usage row (nothing was produced). A failure is logged: the sweep expires it."""
        if ticket.reservation_id is None or self._reservations is None:
            return False
        try:
            return await self._reservations.release(ticket.reservation_id, self._clock())
        except Exception:  # noqa: BLE001 - the reservation expires by itself
            logger.exception("reservation %s could not be released", ticket.reservation_id)
            return False

    def _record(
        self,
        ticket: Ticket,
        user_id: str,
        email: str,
        worker_id: Optional[str],
        owner: Optional[str],
        applied: float,
        input_tokens: int,
        output_tokens: int,
        partial: bool,
        backend_instance_id: Optional[str] = None,
        audio_seconds: Optional[float] = None,
    ) -> UsageRecord:
        return UsageRecord(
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
            partial=partial,
            backend_instance_id=backend_instance_id,
            audio_seconds=audio_seconds,
        )

    async def _store(self, ticket: Ticket, record: UsageRecord, *, partial: bool) -> None:
        """Write the usage row; with a reservation, settle it in the same transaction (usage and state land together).

        A write failure is logged and the answer still goes out. With a reservation it stays ``held`` until it expires.
        """
        try:
            if ticket.reservation_id is not None and self._reservations is not None:
                if not await self._reservations.settle(ticket.reservation_id, record, record.at, partial=partial):
                    # Already settled, released or expired: writing the row again would charge twice.
                    logger.warning("reservation %s was not held; usage of %s not recorded", ticket.reservation_id, ticket.model)
            else:
                await self._ledger.record(record)
        except Exception:  # noqa: BLE001 - the answer is already produced
            logger.exception("usage of %s could not be recorded", ticket.model)

class PostgresWorkerOwners:
    """``owner_user_id`` of a worker, read from ``pleiades.workers``.

    ``weights.is_local`` compares User_Ids. A worker without ``owner_user_id`` (or an unknown worker) has no owner, so
    a job routed to it is weighted as shared. There is no e-mail fallback; ``minha-gpu/`` requests are local by name.
    """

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
                text('SELECT owner_user_id::text AS owner_user_id FROM "pleiades"."workers" WHERE id = :id'),
                {"id": worker_id},
            ).first()
        return (row.owner_user_id or None) if row is not None else None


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
