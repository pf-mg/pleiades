"""``UsageLedger``: the ``pleiades.usage`` table and the quota windows.

* ``record`` stores one finished request with its real tokens, its weight and its weighted tokens.
* ``window_totals`` adds the weighted tokens of one user (by ``user_id``, all keys and clients together; the e-mail is only a label) in three
  windows. The 5 h window slides. The week (starts on Monday) and the month are calendar windows in the zone
  ``PLEIADES_TIMEZONE`` (default ``America/Sao_Paulo``). Usage on the user's own worker has weight 0, so it adds nothing.

The module does not import the gateway, so it can be tested alone.
"""

from __future__ import annotations

import asyncio
import os
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Mapping, Optional, Protocol
from zoneinfo import ZoneInfo

from server.quotas.weights import weighted_tokens

DEFAULT_TIMEZONE = "America/Sao_Paulo"
FIVE_HOURS = timedelta(hours=5)
WINDOWS = ("5h", "week", "month")
CLIENTS = frozenset({"rocket-web", "rocket-desktop", "other"})


@dataclass(frozen=True)
class UsageRecord:
    user_id: str
    email: str
    model: str
    requested_model: str
    input_tokens: int
    output_tokens: int
    weight: float
    at: datetime
    worker_id: Optional[str] = None
    local: bool = False
    client: str = "other"
    partial: bool = False
    backend_instance_id: Optional[str] = None
    audio_seconds: Optional[float] = None

    @property
    def weighted_tokens(self) -> float:
        return weighted_tokens(self.input_tokens, self.output_tokens, self.weight)


def timezone_from_env(env: Optional[Mapping[str, str]] = None) -> ZoneInfo:
    env = os.environ if env is None else env
    return ZoneInfo(env.get("PLEIADES_TIMEZONE") or DEFAULT_TIMEZONE)


def window_starts(now: datetime, zone: ZoneInfo) -> dict[str, datetime]:
    """Start of each window at ``now``. ``now`` must be timezone-aware."""
    local = now.astimezone(zone)
    midnight = local.replace(hour=0, minute=0, second=0, microsecond=0)
    week = midnight - timedelta(days=midnight.weekday())
    month = midnight.replace(day=1)
    return {"5h": now - FIVE_HOURS, "week": week, "month": month}


class UsageStore(Protocol):
    async def insert(self, record: UsageRecord) -> None: ...

    async def sum_between(self, user_id: str, since: datetime, until: datetime) -> float: ...

    async def events_since(self, user_id: str, since: datetime, until: datetime) -> list[tuple[datetime, float]]: ...


class MemoryUsageStore:
    """In-process store, for tests and for a gateway started without a database."""

    def __init__(self) -> None:
        self.records: list[UsageRecord] = []

    async def insert(self, record: UsageRecord) -> None:
        self.records.append(record)

    async def sum_between(self, user_id: str, since: datetime, until: datetime) -> float:
        return sum(r.weighted_tokens for r in self.records if r.user_id == user_id and since <= r.at <= until)

    async def events_since(self, user_id: str, since: datetime, until: datetime) -> list[tuple[datetime, float]]:
        rows = [(r.at, r.weighted_tokens) for r in self.records if r.user_id == user_id and since <= r.at <= until]
        return sorted(rows, key=lambda row: row[0])


class PostgresUsageStore:
    """``pleiades.usage`` through SQLAlchemy and psycopg, run in a worker thread."""

    def __init__(self, database_url: str) -> None:
        from sqlalchemy import create_engine  # noqa: PLC0415

        from server.database import sqlalchemy_url  # noqa: PLC0415

        self._engine = create_engine(sqlalchemy_url(database_url), pool_pre_ping=True, pool_size=2, max_overflow=0)

    async def insert(self, record: UsageRecord) -> None:
        await asyncio.to_thread(self._insert, record)

    def _insert(self, record: UsageRecord) -> None:
        from sqlalchemy import text  # noqa: PLC0415

        with self._engine.begin() as conn:
            conn.execute(
                text(
                    'INSERT INTO "pleiades"."usage" (user_id, email, model, requested_model, worker_id, input_tokens, '
                    "output_tokens, weight, weighted_tokens, local, at, client, partial, backend_instance_id, audio_seconds) VALUES (:user_id, :email, :model, :requested, "
                    ":worker, :input, :output, :weight, :weighted, :local, :at, :client, :partial, CAST(:backend_instance AS uuid), :audio_seconds)"
                ),
                {
                    "user_id": record.user_id,
                    "email": record.email,
                    "model": record.model,
                    "requested": record.requested_model,
                    "worker": record.worker_id,
                    "input": record.input_tokens,
                    "output": record.output_tokens,
                    "weight": record.weight,
                    "weighted": record.weighted_tokens,
                    "local": record.local,
                    "at": record.at,
                    "client": record.client,
                    "partial": record.partial,
                    "backend_instance": record.backend_instance_id,
                    "audio_seconds": record.audio_seconds,
                },
            )

    async def sum_between(self, user_id: str, since: datetime, until: datetime) -> float:
        return await asyncio.to_thread(self._sum_between, user_id, since, until)

    def _sum_between(self, user_id: str, since: datetime, until: datetime) -> float:
        from sqlalchemy import text  # noqa: PLC0415

        with self._engine.connect() as conn:
            total = conn.execute(
                text(
                    'SELECT COALESCE(SUM(weighted_tokens), 0) FROM "pleiades"."usage" '
                    "WHERE user_id = :user_id AND at >= :since AND at <= :until"
                ),
                {"user_id": user_id, "since": since, "until": until},
            ).scalar_one()
        return float(total)

    async def events_since(self, user_id: str, since: datetime, until: datetime) -> list[tuple[datetime, float]]:
        return await asyncio.to_thread(self._events_since, user_id, since, until)

    def _events_since(self, user_id: str, since: datetime, until: datetime) -> list[tuple[datetime, float]]:
        from sqlalchemy import text  # noqa: PLC0415

        with self._engine.connect() as conn:
            rows = conn.execute(
                text(
                    'SELECT at, weighted_tokens FROM "pleiades"."usage" '
                    "WHERE user_id = :user_id AND at >= :since AND at <= :until ORDER BY at"
                ),
                {"user_id": user_id, "since": since, "until": until},
            ).all()
        return [(row.at, float(row.weighted_tokens)) for row in rows]


class UsageLedger:
    def __init__(self, store: UsageStore, zone: Optional[ZoneInfo] = None) -> None:
        self._store = store
        self._zone = zone or timezone_from_env()

    @property
    def zone(self) -> ZoneInfo:
        return self._zone

    async def record(self, record: UsageRecord) -> None:
        if record.client not in CLIENTS:
            raise ValueError(f"unknown client: {record.client}")
        await self._store.insert(record)

    async def window_totals(self, user_id: str, now: datetime) -> dict[str, float]:
        starts = window_starts(now, self._zone)
        return {name: await self._store.sum_between(user_id, starts[name], now) for name in WINDOWS}

    async def events_5h(self, user_id: str, now: datetime) -> list[tuple[datetime, float]]:
        """Usage rows of the last 5 h as ``(at, weighted_tokens)``, oldest first."""
        return await self._store.events_since(user_id, now - FIVE_HOURS, now)
