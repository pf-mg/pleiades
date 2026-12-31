"""Quota reservations.

A chat request holds an estimated number of weighted tokens from admission until it settles. This module keeps the
pure functions of that mechanism; it does not import the gateway, so it can be tested alone.

* ``estimate_tokens``: prompt estimate (UTF-8 bytes of ``messages`` and ``tools`` divided by 3, rounded up) plus the
  output estimate (``max_tokens`` capped at the Output_Cap, or the Output_Default when absent).
* ``estimated_weighted_tokens``: the estimate multiplied by the weight that applies at admission.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import uuid
from dataclasses import dataclass, replace
from datetime import datetime, timedelta
from typing import Any, Callable, Mapping, Optional, Protocol, Sequence
from zoneinfo import ZoneInfo

from server.quotas.admission import LOW, NORMAL, WAIT_LOW, Admission, AdmissionState, admit
from server.quotas.ledger import WINDOWS, timezone_from_env, window_starts
from server.scheduler.queue import NORMAL_PRIORITY

DEFAULT_OUTPUT_TOKENS = 2048
MAX_OUTPUT_TOKENS = 8192
BYTES_PER_TOKEN = 3
DEFAULT_MAX_INFLIGHT = 4
DEFAULT_RESERVATION_TTL_SECONDS = 900
TOO_MANY_REQUESTS = "too_many_requests"
TOO_MANY_RETRY_AFTER_SECONDS = 5
HELD = "held"
SETTLED = "settled"
PARTIAL_SETTLED = "partial_settled"
RELEASED = "released"
EXPIRED = "expired"


def _positive_int_setting(env: Optional[Mapping[str, str]], name: str, default: int) -> int:
    env = os.environ if env is None else env
    raw = env.get(name)
    if raw is None or not raw.strip():
        return default
    try:
        value = int(raw.strip())
    except ValueError:
        raise ValueError(f"{name} must be a whole number of tokens") from None
    if value < 1:
        raise ValueError(f"{name} must be at least 1")
    return value


def default_output_tokens(env: Optional[Mapping[str, str]] = None) -> int:
    """Output_Default: output tokens assumed when the request has no ``max_tokens``."""
    return _positive_int_setting(env, "PLEIADES_RESERVATION_DEFAULT_OUTPUT_TOKENS", DEFAULT_OUTPUT_TOKENS)


def max_output_tokens(env: Optional[Mapping[str, str]] = None) -> int:
    """Output_Cap: the largest output estimate a reservation may hold."""
    return _positive_int_setting(env, "PLEIADES_RESERVATION_MAX_OUTPUT_TOKENS", MAX_OUTPUT_TOKENS)


def estimate_tokens(
    messages_bytes: int,
    tools_bytes: int,
    max_tokens: Optional[int],
    *,
    default_output: int = DEFAULT_OUTPUT_TOKENS,
    output_cap: int = MAX_OUTPUT_TOKENS,
) -> int:
    """Token_Estimate of a chat request. Deterministic, non-decreasing in the prompt size and in ``max_tokens``, never negative."""
    prompt_bytes = max(messages_bytes, 0) + max(tools_bytes, 0)
    prompt_estimate = -(-prompt_bytes // BYTES_PER_TOKEN)
    output_estimate = default_output if max_tokens is None else max_tokens
    output_estimate = max(min(output_estimate, output_cap), 0)
    return prompt_estimate + output_estimate


def _json_bytes(value: Any) -> int:
    if value is None:
        return 0
    return len(json.dumps(value, ensure_ascii=False, separators=(",", ":"), default=str).encode("utf-8"))


def request_token_estimate(data: Mapping[str, Any], env: Optional[Mapping[str, str]] = None) -> int:
    """Token_Estimate of a chat request body: ``messages`` (or ``prompt``), ``tools`` and ``max_tokens``.

    ``max_completion_tokens`` counts when ``max_tokens`` is absent. A value that is not a whole number is treated as
    absent, so a malformed body gets the Output_Default instead of failing admission.
    """
    requested = data.get("max_tokens")
    if requested is None:
        requested = data.get("max_completion_tokens")
    if isinstance(requested, bool) or not isinstance(requested, int):
        requested = None
    return estimate_tokens(
        _json_bytes(data.get("messages", data.get("prompt"))),
        _json_bytes(data.get("tools")),
        requested,
        default_output=default_output_tokens(env),
        output_cap=max_output_tokens(env),
    )


def prompt_token_estimate(messages: Any, tools: Any = None) -> int:
    """Prompt part of the Token_Estimate: UTF-8 bytes of ``messages`` and ``tools`` divided by 3, rounded up."""
    return estimate_tokens(_json_bytes(messages), _json_bytes(tools), 0)


def estimated_weighted_tokens(token_estimate: int, weight: float) -> float:
    """Weighted_Tokens held by a reservation: the estimate times the weight that applies at admission."""
    return token_estimate * weight


def output_estimate_from_bytes(text_bytes: int, reasoning_bytes: int = 0) -> int:
    """Output estimate of a response: UTF-8 bytes of the answer plus the reasoning text, divided by 3, rounded up.

    Reasoning counts as output, so the result never decreases when ``reasoning_bytes`` grows.
    """
    return -(-(max(text_bytes, 0) + max(reasoning_bytes, 0)) // BYTES_PER_TOKEN)


def partial_charge(prompt_estimate: int, text_bytes_received: int, weight: float) -> float:
    """Partial_Charge of a cancelled or timed-out request: (prompt estimate + received output estimate) times the weight.

    The received output estimate is the UTF-8 bytes of the text so far divided by 3, rounded up. The caller releases
    the reservation instead of settling when no text was received, so this is not called with zero bytes. The
    ``partial`` flag belongs to the usage row, not to this function.
    """
    received_estimate = output_estimate_from_bytes(text_bytes_received)
    return (max(prompt_estimate, 0) + received_estimate) * weight


def max_inflight_per_user(env: Optional[Mapping[str, str]] = None) -> int:
    """In_Flight_Cap: the largest number of ``held`` reservations of one user."""
    return _positive_int_setting(env, "PLEIADES_MAX_INFLIGHT_PER_USER", DEFAULT_MAX_INFLIGHT)


def reservation_ttl_seconds(env: Optional[Mapping[str, str]] = None) -> int:
    """Reservation_TTL: seconds after creation at which a ``held`` reservation expires."""
    return _positive_int_setting(env, "PLEIADES_RESERVATION_TTL_SECONDS", DEFAULT_RESERVATION_TTL_SECONDS)


@dataclass(frozen=True)
class ReservationRow:
    user_id: str
    estimated_weighted_tokens: float
    state: str
    expires_at: datetime


def is_live(row: ReservationRow, now: datetime) -> bool:
    """A reservation counts only while ``held`` and before its expiry."""
    return row.state == HELD and row.expires_at > now


def held_total(reservations: Sequence[ReservationRow], now: datetime) -> float:
    """Held_Total: estimated weighted tokens of the ``held`` reservations that have not expired."""
    return sum(row.estimated_weighted_tokens for row in reservations if is_live(row, now))


def held_count(reservations: Sequence[ReservationRow], now: datetime) -> int:
    """Number of ``held`` reservations that have not expired (the In_Flight_Cap count)."""
    return sum(1 for row in reservations if is_live(row, now))


def in_flight_ok(held_count: int, cap: int) -> bool:
    """True while the user is below the In_Flight_Cap."""
    return held_count < cap


def admit_with_reservation(
    state: AdmissionState,
    held: Mapping[str, float],
    *,
    held_count: int = 0,
    in_flight_cap: int = DEFAULT_MAX_INFLIGHT,
    own_worker: bool = False,
) -> Admission:
    """Admission that counts the held total of each window. Extends ``admit``; does not replace it.

    A window is exceeded when settled usage plus ``held[window]`` (before the new reservation is added) reaches its
    limit. Over-quota behavior is then the one of ``admit``. A user at the In_Flight_Cap gets ``too_many_requests``
    whatever the windows say. ``own_worker`` requests consume no quota: always ``normal``, no cap, no reservation.
    """
    if own_worker:
        return Admission(NORMAL, NORMAL_PRIORITY)
    if not in_flight_ok(held_count, in_flight_cap):
        return Admission(TOO_MANY_REQUESTS, NORMAL_PRIORITY, TOO_MANY_RETRY_AFTER_SECONDS)
    windows = {
        name: replace(window, used=window.used + held.get(name, 0.0)) for name, window in state.windows.items()
    }
    return admit(replace(state, windows=windows))


def holds_reservation(admission: Admission, *, own_worker: bool = False) -> bool:
    """True when the request is admitted (``normal``, ``low`` or ``wait_low``) and consumes quota."""
    return not own_worker and admission.kind in (NORMAL, LOW, WAIT_LOW)

def settle_reservation(row: ReservationRow, *, partial: bool = False) -> Optional[ReservationRow]:
    """Transition ``held`` to ``settled`` (or ``partial_settled``). Returns ``None``, changing nothing, when not ``held``.

    The store enforces the same guard atomically with ``UPDATE ... WHERE state = 'held'``. When the usage row cannot
    be written the caller does not apply this transition, so the reservation stays ``held`` until it expires.
    """
    if row.state != HELD:
        return None
    return replace(row, state=PARTIAL_SETTLED if partial else SETTLED)


def release_reservation(row: ReservationRow) -> Optional[ReservationRow]:
    """Transition ``held`` to ``released`` (no usage row). Returns ``None``, changing nothing, when not ``held``."""
    if row.state != HELD:
        return None
    return replace(row, state=RELEASED)


def expire_reservation(row: ReservationRow, now: datetime) -> Optional[ReservationRow]:
    """Transition ``held`` to ``expired`` once ``now`` reaches ``expires_at``. ``None`` when not ``held`` or not yet due."""
    if row.state != HELD or row.expires_at > now:
        return None
    return replace(row, state=EXPIRED)

# --- Reservation storage ---------------------------------------------------------------------------------------

PURGE_AFTER = timedelta(days=7)

# Decision made inside the admission transaction: (settled usage per window, Held_Total, held count) -> Admission.
Decide = Callable[[Mapping[str, float], float, int], Admission]


@dataclass(frozen=True)
class Reserved:
    """Outcome of ``ReservationStore.reserve``. ``reservation_id`` is ``None`` when the request holds nothing."""

    admission: Admission
    reservation_id: Optional[int] = None


class ReservationStore(Protocol):
    async def reserve(
        self, user_id: str, estimated: float, decide: Decide, now: datetime, ttl_seconds: Optional[int] = None
    ) -> Reserved: ...

    async def settle(self, reservation_id: int, usage: Any, now: datetime, *, partial: bool = False) -> bool: ...

    async def release(self, reservation_id: int, now: datetime) -> bool: ...

    async def sweep_expired(self, now: datetime) -> int: ...

    async def release_all_held(self, before: datetime, now: datetime) -> int: ...

    async def purge_old(self, now: datetime) -> int: ...


def canonical_user_id(user_id: str) -> str:
    """Lowercase canonical form of a UUID. Raises ``ValueError`` for anything else."""
    return str(uuid.UUID(str(user_id)))


def advisory_lock_key(user_id: str) -> int:
    """Stable signed 64-bit key of the per-user admission lock (same value in every process and Python version)."""
    digest = hashlib.blake2b(f"pleiades:quota:{canonical_user_id(user_id)}".encode(), digest_size=8).digest()
    return int.from_bytes(digest, "big", signed=True)


@dataclass
class _Held:
    id: int
    user_id: str
    estimated: float
    state: str
    created_at: datetime
    expires_at: datetime
    ended_at: Optional[datetime] = None
    usage: Any = None


class MemoryReservationStore:
    """In-process store, for tests and for a gateway started without a database.

    ``settled`` returns the settled usage per window of a user at ``now`` (default: nothing used). ``usage_rows`` holds
    the usage records written by ``settle``.
    """

    def __init__(
        self,
        settled: Optional[Callable[[str, datetime], Mapping[str, float]]] = None,
        ttl_seconds: Optional[int] = None,
    ) -> None:
        self._settled = settled or (lambda user_id, now: {name: 0.0 for name in WINDOWS})
        self._ttl = ttl_seconds
        self._rows: dict[int, _Held] = {}
        self._next_id = 1
        self.usage_rows: list[Any] = []

    def rows(self) -> list[_Held]:
        return list(self._rows.values())

    async def reserve(
        self, user_id: str, estimated: float, decide: Decide, now: datetime, ttl_seconds: Optional[int] = None
    ) -> Reserved:
        user = canonical_user_id(user_id)
        live = [r for r in self._rows.values() if r.user_id == user and r.state == HELD and r.expires_at > now]
        admission = decide(self._settled(user, now), sum(r.estimated for r in live), len(live))
        if not holds_reservation(admission):
            return Reserved(admission)
        ttl = ttl_seconds or self._ttl or reservation_ttl_seconds()
        row = _Held(self._next_id, user, float(estimated), HELD, now, now + timedelta(seconds=ttl))
        self._next_id += 1
        self._rows[row.id] = row
        return Reserved(admission, row.id)

    async def settle(self, reservation_id: int, usage: Any, now: datetime, *, partial: bool = False) -> bool:
        row = self._rows.get(reservation_id)
        # An expired reservation (a request longer than the TTL) still gets its usage row, once: the state leaves
        # ``expired`` for ``settled``, so a second call finds nothing to settle. Released or settled ones write nothing.
        if row is None or row.state not in (HELD, EXPIRED):
            return False
        row.state = PARTIAL_SETTLED if partial else SETTLED
        row.ended_at = now
        row.usage = usage
        self.usage_rows.append(usage)
        return True

    async def release(self, reservation_id: int, now: datetime) -> bool:
        row = self._rows.get(reservation_id)
        if row is None or row.state != HELD:
            return False
        row.state = RELEASED
        row.ended_at = now
        return True

    async def sweep_expired(self, now: datetime) -> int:
        due = [r for r in self._rows.values() if r.state == HELD and r.expires_at <= now]
        for row in due:
            row.state = EXPIRED
        return len(due)

    async def release_all_held(self, before: datetime, now: datetime) -> int:
        stale = [r for r in self._rows.values() if r.state == HELD and r.created_at < before]
        for row in stale:
            row.state = RELEASED
            row.ended_at = now
        return len(stale)

    async def purge_old(self, now: datetime) -> int:
        limit = now - PURGE_AFTER
        old = [r.id for r in self._rows.values() if r.state != HELD and (r.ended_at or r.expires_at) < limit]
        for row_id in old:
            del self._rows[row_id]
        return len(old)


_USAGE_INSERT = (
    'INSERT INTO "pleiades"."usage" (user_id, email, model, requested_model, worker_id, input_tokens, output_tokens, '
    "weight, weighted_tokens, local, at, client, partial, backend_instance_id, audio_seconds) VALUES (CAST(:user_id AS uuid), :email, :model, "
    ":requested, :worker, :input, :output, :weight, :weighted, :local, :at, :client, :partial, CAST(:backend_instance AS uuid), :audio_seconds) "
    "RETURNING id"
)


def usage_params(usage: Any, user_id: str, partial: bool) -> dict[str, Any]:
    """Columns of the ``usage`` row of a settlement, read from a ``UsageRecord``-shaped object.

    Duck-typed on purpose: only the attributes below are read, so this does not depend on how ``UsageRecord`` is
    declared in ``ledger.py``. ``email`` is only the label snapshot column, never used in a filter or join.
    """
    return {
        "user_id": user_id,
        "email": getattr(usage, "email", None) or "",
        "model": usage.model,
        "requested": usage.requested_model,
        "worker": getattr(usage, "worker_id", None),
        "input": usage.input_tokens,
        "output": usage.output_tokens,
        "weight": usage.weight,
        "weighted": usage.weighted_tokens,
        "local": getattr(usage, "local", False),
        "at": usage.at,
        "client": getattr(usage, "client", "other"),
        "partial": partial,
        "backend_instance": getattr(usage, "backend_instance_id", None),
        "audio_seconds": getattr(usage, "audio_seconds", None),
    }


class PostgresReservationStore:
    """``pleiades.quota_reservations`` through SQLAlchemy and psycopg, run in a worker thread.

    Admission and settlement of one user both run under ``pg_advisory_xact_lock`` of that user, so a reader never
    sees a reservation counted both as held and as settled usage.
    """

    def __init__(self, database_url: str, zone: Optional[ZoneInfo] = None) -> None:
        from sqlalchemy import create_engine  # noqa: PLC0415

        from server.database import sqlalchemy_url  # noqa: PLC0415

        self._engine = create_engine(sqlalchemy_url(database_url), pool_pre_ping=True, pool_size=5, max_overflow=5)
        self._zone = zone or timezone_from_env()

    def dispose(self) -> None:
        self._engine.dispose()

    @staticmethod
    def _lock(conn: Any, user_id: str) -> None:
        from sqlalchemy import text  # noqa: PLC0415

        conn.execute(text("SELECT pg_advisory_xact_lock(:key)"), {"key": advisory_lock_key(user_id)})

    async def reserve(
        self, user_id: str, estimated: float, decide: Decide, now: datetime, ttl_seconds: Optional[int] = None
    ) -> Reserved:
        ttl = ttl_seconds or reservation_ttl_seconds()
        return await asyncio.to_thread(self._reserve, canonical_user_id(user_id), estimated, decide, now, ttl)

    def _reserve(self, user_id: str, estimated: float, decide: Decide, now: datetime, ttl: int) -> Reserved:
        from sqlalchemy import text  # noqa: PLC0415

        starts = window_starts(now, self._zone)
        with self._engine.begin() as conn:
            self._lock(conn, user_id)
            settled = {
                name: float(
                    conn.execute(
                        text(
                            'SELECT COALESCE(SUM(weighted_tokens), 0) FROM "pleiades"."usage" '
                            "WHERE user_id = CAST(:u AS uuid) AND at >= :since AND at <= :until"
                        ),
                        {"u": user_id, "since": starts[name], "until": now},
                    ).scalar_one()
                )
                for name in WINDOWS
            }
            held = conn.execute(
                text(
                    'SELECT COALESCE(SUM(estimated_weighted_tokens), 0) AS total, count(*) AS n '
                    'FROM "pleiades"."quota_reservations" '
                    "WHERE user_id = CAST(:u AS uuid) AND state = 'held' AND expires_at > :now"
                ),
                {"u": user_id, "now": now},
            ).one()
            admission = decide(settled, float(held.total), int(held.n))
            if not holds_reservation(admission):
                return Reserved(admission)
            reservation_id = conn.execute(
                text(
                    'INSERT INTO "pleiades"."quota_reservations" (user_id, estimated_weighted_tokens, created_at, '
                    "expires_at) VALUES (CAST(:u AS uuid), :est, :now, :exp) RETURNING id"
                ),
                {"u": user_id, "est": estimated, "now": now, "exp": now + timedelta(seconds=ttl)},
            ).scalar_one()
        return Reserved(admission, int(reservation_id))

    async def settle(self, reservation_id: int, usage: Any, now: datetime, *, partial: bool = False) -> bool:
        return await asyncio.to_thread(self._settle, reservation_id, usage, now, partial)

    def _settle(self, reservation_id: int, usage: Any, now: datetime, partial: bool) -> bool:
        """State change and usage row in one transaction. Any error rolls both back: the reservation stays ``held``.

        A reservation the sweep already marked ``expired`` (the request outlived the Reservation_TTL) is settled
        too, because the usage is real. The state guard still makes it happen once: afterwards the row is
        ``settled``. ``released`` and already settled reservations return ``False`` and write nothing.
        """
        from sqlalchemy import text  # noqa: PLC0415

        with self._engine.begin() as conn:
            owner = conn.execute(
                text('SELECT user_id::text FROM "pleiades"."quota_reservations" WHERE id = :id'),
                {"id": reservation_id},
            ).scalar_one_or_none()
            if owner is None:
                return False
            self._lock(conn, owner)
            moved = conn.execute(
                text(
                    'UPDATE "pleiades"."quota_reservations" SET state = :state, settled_at = :now '
                    "WHERE id = :id AND state IN ('held', 'expired') RETURNING id"
                ),
                {"state": PARTIAL_SETTLED if partial else SETTLED, "now": now, "id": reservation_id},
            ).scalar_one_or_none()
            if moved is None:
                return False
            usage_id = conn.execute(text(_USAGE_INSERT), usage_params(usage, owner, partial)).scalar_one()
            conn.execute(
                text('UPDATE "pleiades"."quota_reservations" SET usage_id = :usage WHERE id = :id'),
                {"usage": usage_id, "id": reservation_id},
            )
        return True

    async def release(self, reservation_id: int, now: datetime) -> bool:
        return await asyncio.to_thread(self._release, reservation_id, now)

    def _release(self, reservation_id: int, now: datetime) -> bool:
        from sqlalchemy import text  # noqa: PLC0415

        with self._engine.begin() as conn:
            row = conn.execute(
                text(
                    'UPDATE "pleiades"."quota_reservations" SET state = \'released\', settled_at = :now '
                    "WHERE id = :id AND state = 'held' RETURNING id"
                ),
                {"now": now, "id": reservation_id},
            ).scalar_one_or_none()
        return row is not None

    async def sweep_expired(self, now: datetime) -> int:
        return await asyncio.to_thread(
            self._count,
            'UPDATE "pleiades"."quota_reservations" SET state = \'expired\' '
            "WHERE state = 'held' AND expires_at <= :now",
            {"now": now},
        )

    async def release_all_held(self, before: datetime, now: datetime) -> int:
        return await asyncio.to_thread(
            self._count,
            'UPDATE "pleiades"."quota_reservations" SET state = \'released\', settled_at = :now '
            "WHERE state = 'held' AND created_at < :before",
            {"now": now, "before": before},
        )

    async def purge_old(self, now: datetime) -> int:
        return await asyncio.to_thread(
            self._count,
            'DELETE FROM "pleiades"."quota_reservations" '
            "WHERE state <> 'held' AND COALESCE(settled_at, expires_at) < :limit",
            {"limit": now - PURGE_AFTER},
        )

    def _count(self, sql: str, params: dict[str, Any]) -> int:
        from sqlalchemy import text  # noqa: PLC0415

        with self._engine.begin() as conn:
            return int(conn.execute(text(sql), params).rowcount)
