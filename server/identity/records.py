"""Identity records: latest label snapshot per ``user_id`` (Requirements 1.7, 8.6).

The e-mail here is a label only. Never use it for lookup or quota.
"""
from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Optional, Protocol

logger = logging.getLogger(__name__)

WRITE_INTERVAL = timedelta(seconds=60)


@dataclass(frozen=True)
class IdentityRecord:
    user_id: str
    email: str
    name: Optional[str]
    first_seen_at: datetime
    last_seen_at: datetime
    key_created_at: Optional[datetime] = None
    key_expires_at: Optional[datetime] = None
    key_last_used_at: Optional[datetime] = None


def should_write(
    last_written_at: Optional[datetime],
    last_email: Optional[str],
    email: str,
    now: datetime,
    *,
    interval: timedelta = WRITE_INTERVAL,
) -> bool:
    """Pure throttle: write when never written, the e-mail changed, or ``interval`` elapsed."""
    if last_written_at is None or last_email is None:
        return True
    if email != last_email:
        return True
    return now - last_written_at >= interval


class IdentityStore(Protocol):
    def upsert(
        self,
        user_id: str,
        email: str,
        now: datetime,
        *,
        name: Optional[str] = None,
        key_created_at: Optional[datetime] = None,
        key_expires_at: Optional[datetime] = None,
        key_last_used_at: Optional[datetime] = None,
        key_snapshot: bool = True,
    ) -> bool:
        """Write the snapshot if the throttle allows it. Return True when a write happened.

        With ``key_snapshot=False`` (the service-key path, which knows no key) the stored Key_Metadata is kept,
        and a ``None`` name never replaces a stored one.
        """

    def get(self, user_id: str) -> Optional[IdentityRecord]: ...

    def list_page(self, page: int, page_size: int) -> tuple[list[IdentityRecord], int]:
        """Records ordered by ``last_seen_at`` descending (then ``user_id``), 1-based page, plus the total."""

    def search(self, text: str, limit: int = 50) -> list[IdentityRecord]:
        """Case-insensitive substring match on e-mail, name or user_id."""


async def owner_label(identities: Optional["IdentityStore"], user_id: Optional[str]) -> Optional[str]:
    """The e-mail label stored for ``user_id``, or ``None``. A label is shown to people and never decides anything."""
    if identities is None or not user_id:
        return None
    try:
        record = await asyncio.to_thread(identities.get, user_id)
    except Exception:  # noqa: BLE001 - a label is not worth failing the request
        logger.exception("identity record could not be read")
        return None
    return record.email if record is not None and record.email else None


class IdentityRecorder:
    """Writes the Identity_Record of each authenticated request (Requirement 1.7), through ``store``.

    The throttle of :func:`should_write` also runs here, per process, so a request inside the interval with the
    same e-mail costs no database round trip. A failed write is logged and never fails the request.
    """

    MAX_TRACKED = 10_000

    def __init__(self, store: IdentityStore, clock: Optional[Callable[[], datetime]] = None) -> None:
        self._store = store
        self._clock = clock or (lambda: datetime.now(timezone.utc))
        self._seen: dict[str, tuple[datetime, str]] = {}

    async def __call__(self, identity: Any, key_snapshot: bool) -> None:
        user_id, email = identity.user_id, identity.email
        if not user_id or not email:
            return
        now = self._clock()
        last = self._seen.get(user_id)
        if not should_write(last[0] if last else None, last[1] if last else None, email, now):
            return
        if len(self._seen) >= self.MAX_TRACKED:
            self._seen.clear()
        self._seen[user_id] = (now, email)
        try:
            await asyncio.to_thread(
                self._store.upsert,
                user_id,
                email,
                now,
                name=identity.name,
                key_created_at=identity.key_created_at,
                key_expires_at=identity.key_expires_at,
                key_last_used_at=identity.key_last_used_at,
                key_snapshot=key_snapshot,
            )
        except Exception:  # noqa: BLE001 - a label is not worth failing the request
            self._seen.pop(user_id, None)
            logger.exception("identity record could not be written")


class MemoryIdentityStore:
    def __init__(self) -> None:
        self._rows: dict[str, IdentityRecord] = {}

    def upsert(
        self,
        user_id: str,
        email: str,
        now: datetime,
        *,
        name: Optional[str] = None,
        key_created_at: Optional[datetime] = None,
        key_expires_at: Optional[datetime] = None,
        key_last_used_at: Optional[datetime] = None,
        key_snapshot: bool = True,
    ) -> bool:
        current = self._rows.get(user_id)
        if current is not None and not should_write(current.last_seen_at, current.email, email, now):
            return False
        if not key_snapshot and current is not None:
            key_created_at, key_expires_at, key_last_used_at = (
                current.key_created_at,
                current.key_expires_at,
                current.key_last_used_at,
            )
        self._rows[user_id] = IdentityRecord(
            user_id=user_id,
            email=email,
            name=name if name is not None or current is None else current.name,
            first_seen_at=current.first_seen_at if current else now,
            last_seen_at=now,
            key_created_at=key_created_at,
            key_expires_at=key_expires_at,
            key_last_used_at=key_last_used_at,
        )
        return True

    def get(self, user_id: str) -> Optional[IdentityRecord]:
        row = self._rows.get(user_id)
        return replace(row) if row else None

    def list_page(self, page: int, page_size: int) -> tuple[list[IdentityRecord], int]:
        ordered = sorted(self._rows.values(), key=lambda r: (-r.last_seen_at.timestamp(), r.user_id))
        start = max(page - 1, 0) * page_size
        return ordered[start : start + page_size], len(ordered)

    def search(self, text: str, limit: int = 50) -> list[IdentityRecord]:
        needle = text.strip().lower()
        hits = [
            r
            for r in self._rows.values()
            if needle in r.email.lower() or needle in (r.name or "").lower() or needle in r.user_id.lower()
        ]
        hits.sort(key=lambda r: (r.email.lower(), r.user_id))
        return hits[:limit]


_COLUMNS = (
    "user_id::text AS user_id, email, name, first_seen_at, last_seen_at, "
    "key_created_at, key_expires_at, key_last_used_at"
)


def _record(row) -> IdentityRecord:
    return IdentityRecord(
        user_id=row.user_id,
        email=row.email,
        name=row.name,
        first_seen_at=row.first_seen_at,
        last_seen_at=row.last_seen_at,
        key_created_at=row.key_created_at,
        key_expires_at=row.key_expires_at,
        key_last_used_at=row.key_last_used_at,
    )


def _like_pattern(value: str) -> str:
    escaped = value.strip().lower().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


class PostgresIdentityStore:
    """``pleiades.identities`` through SQLAlchemy and psycopg (table created by migration 0012).

    The throttle of :func:`should_write` runs inside the ``ON CONFLICT ... WHERE`` clause, so concurrent
    gateway workers cannot both write inside one interval.
    """

    def __init__(self, database_url: str) -> None:
        from sqlalchemy import create_engine  # noqa: PLC0415

        from server.database import sqlalchemy_url  # noqa: PLC0415

        self._engine = create_engine(sqlalchemy_url(database_url), pool_pre_ping=True, pool_size=1, max_overflow=0)

    def upsert(
        self,
        user_id: str,
        email: str,
        now: datetime,
        *,
        name: Optional[str] = None,
        key_created_at: Optional[datetime] = None,
        key_expires_at: Optional[datetime] = None,
        key_last_used_at: Optional[datetime] = None,
        key_snapshot: bool = True,
    ) -> bool:
        from sqlalchemy import text  # noqa: PLC0415

        keys = (
            "key_created_at = EXCLUDED.key_created_at, key_expires_at = EXCLUDED.key_expires_at, "
            "key_last_used_at = EXCLUDED.key_last_used_at"
            if key_snapshot
            else "key_created_at = i.key_created_at, key_expires_at = i.key_expires_at, "
            "key_last_used_at = i.key_last_used_at"
        )
        with self._engine.begin() as conn:
            row = conn.execute(
                text(
                    'INSERT INTO "pleiades"."identities" AS i '
                    "(user_id, email, name, first_seen_at, last_seen_at, "
                    "key_created_at, key_expires_at, key_last_used_at) "
                    "VALUES (CAST(:user_id AS uuid), :email, :name, :now, :now, :kc, :ke, :kl) "
                    "ON CONFLICT (user_id) DO UPDATE SET email = EXCLUDED.email, "
                    "name = COALESCE(EXCLUDED.name, i.name), "
                    f"last_seen_at = EXCLUDED.last_seen_at, {keys} "
                    "WHERE i.email IS DISTINCT FROM EXCLUDED.email "
                    "OR EXCLUDED.last_seen_at - i.last_seen_at >= make_interval(secs => :interval) "
                    "RETURNING 1"
                ),
                {
                    "user_id": user_id,
                    "email": email,
                    "name": name,
                    "now": now,
                    "kc": key_created_at,
                    "ke": key_expires_at,
                    "kl": key_last_used_at,
                    "interval": WRITE_INTERVAL.total_seconds(),
                },
            ).first()
        return row is not None

    def get(self, user_id: str) -> Optional[IdentityRecord]:
        from sqlalchemy import text  # noqa: PLC0415

        with self._engine.connect() as conn:
            row = conn.execute(
                text(f'SELECT {_COLUMNS} FROM "pleiades"."identities" WHERE user_id = CAST(:user_id AS uuid)'),
                {"user_id": user_id},
            ).first()
        return _record(row) if row else None

    def list_page(self, page: int, page_size: int) -> tuple[list[IdentityRecord], int]:
        from sqlalchemy import text  # noqa: PLC0415

        offset = max(page - 1, 0) * page_size
        with self._engine.connect() as conn:
            total = conn.execute(text('SELECT count(*) FROM "pleiades"."identities"')).scalar_one()
            rows = conn.execute(
                text(
                    f'SELECT {_COLUMNS} FROM "pleiades"."identities" '
                    "ORDER BY last_seen_at DESC, user_id LIMIT :limit OFFSET :offset"
                ),
                {"limit": page_size, "offset": offset},
            ).all()
        return [_record(r) for r in rows], int(total)

    def search(self, text: str, limit: int = 50) -> list[IdentityRecord]:
        from sqlalchemy import text as sql  # noqa: PLC0415

        with self._engine.connect() as conn:
            rows = conn.execute(
                sql(
                    f'SELECT {_COLUMNS} FROM "pleiades"."identities" '
                    "WHERE lower(email) LIKE :p ESCAPE '\\' OR lower(coalesce(name, '')) LIKE :p ESCAPE '\\' "
                    "OR user_id::text LIKE :p ESCAPE '\\' "
                    "ORDER BY lower(email), user_id LIMIT :limit"
                ),
                {"p": _like_pattern(text), "limit": limit},
            ).all()
        return [_record(r) for r in rows]
