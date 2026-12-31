"""Worker registration and Worker_Token management.

* An administrator creates a one-time *registration code* in the panel
  (``POST /pleiades/admin/workers/registration-codes``). A personal code, for the GPU of one
  user, is created with ``owner_user_id`` by the client-port route in ``server/workers/personal.py``.
* The worker exchanges the code for a Worker_Token with ``POST /pleiades/worker/register``.
  The token is shown once. Only its SHA-256 hash is stored, and so is the hash of the code.
* ``POST /pleiades/worker/unregister`` revokes the token and takes the worker out of the
  active list. A revoked token never authenticates again.

The Worker_Token is accepted only by ``/pleiades/worker/*`` routes. Personal keys and the
Rocket Web service key are not looked up here, so they are refused on those routes.

The module does not import the gateway at import time, so it can be tested alone.
"""

from __future__ import annotations

import asyncio
import hashlib
import logging
import os
import secrets
import uuid
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from typing import Any, Awaitable, Callable, Literal, Mapping, Optional, Protocol

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from server.audit import AuditEvent, AuditSink, log_sink
from server.identity.records import IdentityStore, owner_label
from server.quotas.reservations import canonical_user_id

logger = logging.getLogger(__name__)

WORKER_ROUTE_PREFIX = "/pleiades/worker"
ADMIN_ROUTE_PREFIX = "/pleiades/admin/workers"
CODE_PREFIX = "pld_rc_"
TOKEN_PREFIX = "pld_wk_"
DEFAULT_CODE_TTL_SECONDS = 3600
MIN_CODE_TTL_SECONDS = 60
MAX_CODE_TTL_SECONDS = 7 * 24 * 3600
MAX_NAME = 100
INVALID_CODE_MESSAGE = "The registration code is invalid, expired or already used."

PRIVATE = "private"
SHARED = "shared"
SHARING_MESSAGE = "The sharing mode must be 'private' or 'shared'."

DEFAULT_ROTATION_OVERLAP_HOURS = 24
ENROLL_AGAIN = "enroll again"
CURRENT = "current"
NEXT = "next"


def hash_secret(value: str) -> str:
    """SHA-256 of a code or token. Both are random with 192 bits or more, so a plain hash is enough."""
    return hashlib.sha256(value.encode("utf-8")).hexdigest()


def new_code() -> str:
    return CODE_PREFIX + secrets.token_urlsafe(24)


def new_token() -> str:
    return TOKEN_PREFIX + secrets.token_urlsafe(32)


def token_match(
    presented_hash: str,
    *,
    token_hash: Optional[str],
    next_token_hash: Optional[str] = None,
    token_expires_at: Optional[datetime] = None,
    next_token_expires_at: Optional[datetime] = None,
    now: datetime,
) -> Optional[str]:
    """Which hash a presented token matches, ``"current"`` or ``"next"``, or ``None`` when it is not valid.

    A hash is valid when it is set, equals the presented hash and its expiry (when set) is later than ``now``.
    After a rotation ``token_expires_at`` of the current hash is the end of the overlap window, and the next hash
    is valid from the rotation until ``next_token_expires_at`` (none by default). After promotion the old hash is
    gone, and after revocation both are gone, so neither matches.
    """
    if token_hash is not None and secrets.compare_digest(token_hash, presented_hash):
        if token_expires_at is None or token_expires_at > now:
            return CURRENT
    if next_token_hash is not None and secrets.compare_digest(next_token_hash, presented_hash):
        if next_token_expires_at is None or next_token_expires_at > now:
            return NEXT
    return None


def rotation_overlap(env: Optional[Mapping[str, str]] = None) -> timedelta:
    """Overlap window of a rotation (``PLEIADES_TOKEN_ROTATION_OVERLAP_HOURS``, default 24 hours)."""
    env = os.environ if env is None else env
    try:
        hours = float(env.get("PLEIADES_TOKEN_ROTATION_OVERLAP_HOURS") or DEFAULT_ROTATION_OVERLAP_HOURS)
    except ValueError:
        hours = DEFAULT_ROTATION_OVERLAP_HOURS
    if not 0 < hours < 24 * 365:
        hours = DEFAULT_ROTATION_OVERLAP_HOURS
    return timedelta(hours=hours)


@dataclass(frozen=True)
class WorkerIdentity:
    """A registered worker, as the worker routes see it. Never carries the token."""

    id: str
    name: str
    sharing: str = SHARED
    state: str = "offline"
    # The owner is the User_Id. A worker without one has no owner.
    owner_user_id: Optional[str] = None
    # True when the worker presented its next token during a rotation; the hub promotes it once hello succeeds.
    uses_next_token: bool = False


@dataclass(frozen=True)
class IssuedCode:
    code: str
    expires_at: datetime
    owner_user_id: Optional[str] = None


@dataclass(frozen=True)
class Registration:
    """Result of a registration. ``token`` is the only copy and is never stored."""

    worker: WorkerIdentity
    token: str


@dataclass(frozen=True)
class Rotation:
    """A started rotation. ``token`` is the only copy and is never stored."""

    worker_id: str
    token: str
    overlap_ends_at: datetime
    expires_at: Optional[datetime]
    previous_expires_at: Optional[datetime]  # the old token expiry before the rotation, to undo it


class RegistryError(Exception):
    """Base class of the registry errors."""


class InvalidRegistrationCode(RegistryError):
    """The code does not exist, has expired or was already used. The three cases look the same."""


class InvalidWorkerName(RegistryError):
    pass


class InvalidSharing(RegistryError):
    pass


# --- storage -----------------------------------------------------------------------------


class WorkerStore(Protocol):
    async def add_code(
        self,
        code_hash: str,
        created_by: str,
        owner_user_id: Optional[str],
        expires_at: datetime,
    ) -> None: ...

    async def register(
        self,
        code_hash: str,
        worker_id: str,
        name: str,
        token_hash: str,
        os_name: Optional[str],
        now: datetime,
        sharing: Optional[str] = None,
    ) -> Optional[WorkerIdentity]:
        """Consume the code and create the worker in one step. ``None`` when the code is not usable.

        ``sharing`` only applies to a personal code (one with ``owner_user_id``) and defaults to ``private``.
        A worker without an owner is always ``shared``.
        """
        ...

    async def find_by_token_hash(
        self, token_hash: str, now: Optional[datetime] = None
    ) -> Optional[WorkerIdentity]:
        """The worker whose current or next token has this hash and is not expired. ``None`` otherwise."""
        ...

    async def rotate_token(
        self, worker_id: str, next_hash: str, overlap_ends_at: datetime, next_expires_at: Optional[datetime]
    ) -> tuple[bool, Optional[datetime]]:
        """Store the next hash and end the current token at ``overlap_ends_at`` (or earlier if it already ends sooner).

        Returns ``(False, None)`` for an unknown or revoked worker, else ``(True, previous token_expires_at)``.
        A rotation already pending is replaced.
        """
        ...

    async def promote_next_token(self, worker_id: str) -> bool:
        """The next hash becomes the current one and the old hash is gone. ``False`` when none was pending."""
        ...

    async def cancel_rotation(self, worker_id: str, previous_expires_at: Optional[datetime]) -> None:
        """Drop the pending next hash and restore the previous expiry of the current token."""
        ...

    async def set_token_expiry(self, worker_id: str, expires_at: Optional[datetime]) -> bool:
        """Set or clear the expiry of the current token. ``False`` for an unknown or revoked worker."""
        ...

    async def token_usable(self, worker_id: str, now: datetime) -> bool:
        """``False`` once the worker is revoked or no token (current or next) is valid any more."""
        ...

    async def revoke(self, worker_id: str) -> bool: ...

    async def set_sharing(self, worker_id: str, sharing: str) -> bool:
        """Change the sharing mode of a personal worker. ``False`` when it has no owner or is revoked."""
        ...


@dataclass
class _Code:
    created_by: str
    owner_user_id: Optional[str]
    expires_at: datetime
    used_at: Optional[datetime] = None


class MemoryWorkerStore:
    """In-process store, for tests and for a gateway started without a database."""

    def __init__(self) -> None:
        self._codes: dict[str, _Code] = {}
        self._workers: dict[str, dict[str, Any]] = {}
        self._lock = asyncio.Lock()

    async def add_code(
        self,
        code_hash: str,
        created_by: str,
        owner_user_id: Optional[str],
        expires_at: datetime,
    ) -> None:
        self._codes[code_hash] = _Code(created_by, owner_user_id, expires_at)

    async def register(
        self,
        code_hash: str,
        worker_id: str,
        name: str,
        token_hash: str,
        os_name: Optional[str],
        now: datetime,
        sharing: Optional[str] = None,
    ) -> Optional[WorkerIdentity]:
        async with self._lock:
            code = self._codes.get(code_hash)
            if code is None or code.used_at is not None or code.expires_at <= now:
                return None
            code.used_at = now
            owner = code.owner_user_id
            self._workers[worker_id] = {
                "name": name,
                "token_hash": token_hash,
                "next_token_hash": None,
                "token_expires_at": None,
                "next_token_expires_at": None,
                "state": "offline",
                "owner_user_id": owner,
                "sharing": (sharing or PRIVATE) if owner else SHARED,
                "os": os_name,
            }
            return self._identity(worker_id)

    def _identity(self, worker_id: str) -> WorkerIdentity:
        row = self._workers[worker_id]
        return WorkerIdentity(
            worker_id, row["name"], row["sharing"], row["state"], row["owner_user_id"]
        )

    async def find_by_token_hash(
        self, token_hash: str, now: Optional[datetime] = None
    ) -> Optional[WorkerIdentity]:
        now = now or datetime.now(timezone.utc)
        for worker_id, row in self._workers.items():
            if row["state"] == "revoked":
                continue
            slot = token_match(
                token_hash,
                token_hash=row["token_hash"],
                next_token_hash=row["next_token_hash"],
                token_expires_at=row["token_expires_at"],
                next_token_expires_at=row["next_token_expires_at"],
                now=now,
            )
            if slot is not None:
                return replace(self._identity(worker_id), uses_next_token=slot == NEXT)
        return None

    async def rotate_token(
        self, worker_id: str, next_hash: str, overlap_ends_at: datetime, next_expires_at: Optional[datetime]
    ) -> tuple[bool, Optional[datetime]]:
        row = self._workers.get(worker_id)
        if row is None or row["state"] == "revoked":
            return False, None
        previous = row["token_expires_at"]
        row["next_token_hash"], row["next_token_expires_at"] = next_hash, next_expires_at
        row["token_expires_at"] = overlap_ends_at if previous is None else min(previous, overlap_ends_at)
        return True, previous

    async def promote_next_token(self, worker_id: str) -> bool:
        row = self._workers.get(worker_id)
        if row is None or row["state"] == "revoked" or row["next_token_hash"] is None:
            return False
        row["token_hash"], row["token_expires_at"] = row["next_token_hash"], row["next_token_expires_at"]
        row["next_token_hash"] = row["next_token_expires_at"] = None
        return True

    async def cancel_rotation(self, worker_id: str, previous_expires_at: Optional[datetime]) -> None:
        row = self._workers.get(worker_id)
        if row is not None and row["state"] != "revoked":
            row["next_token_hash"] = row["next_token_expires_at"] = None
            row["token_expires_at"] = previous_expires_at

    async def set_token_expiry(self, worker_id: str, expires_at: Optional[datetime]) -> bool:
        row = self._workers.get(worker_id)
        if row is None or row["state"] == "revoked":
            return False
        row["token_expires_at"] = expires_at
        return True

    async def token_usable(self, worker_id: str, now: datetime) -> bool:
        row = self._workers.get(worker_id)
        if row is None or row["state"] == "revoked":
            return False
        return any(
            hash_ is not None and (expiry is None or expiry > now)
            for hash_, expiry in (
                (row["token_hash"], row["token_expires_at"]),
                (row["next_token_hash"], row["next_token_expires_at"]),
            )
        )

    async def revoke(self, worker_id: str) -> bool:
        row = self._workers.get(worker_id)
        if row is None or row["state"] == "revoked":
            return False
        row["state"] = "revoked"
        row["token_hash"] = row["next_token_hash"] = None
        row["token_expires_at"] = row["next_token_expires_at"] = None
        return True

    async def set_sharing(self, worker_id: str, sharing: str) -> bool:
        row = self._workers.get(worker_id)
        if row is None or row["state"] == "revoked" or not row["owner_user_id"]:
            return False
        row["sharing"] = sharing
        return True


class PostgresWorkerStore:
    """``pleiades.workers`` and ``pleiades.registration_codes`` through SQLAlchemy, in a worker thread."""

    def __init__(self, database_url: str) -> None:
        from sqlalchemy import create_engine  # noqa: PLC0415

        from server.database import sqlalchemy_url  # noqa: PLC0415

        self._engine = create_engine(sqlalchemy_url(database_url), pool_pre_ping=True, pool_size=2, max_overflow=0)

    async def add_code(
        self,
        code_hash: str,
        created_by: str,
        owner_user_id: Optional[str],
        expires_at: datetime,
    ) -> None:
        await asyncio.to_thread(self._add_code, code_hash, created_by, owner_user_id, expires_at)

    def _add_code(
        self,
        code_hash: str,
        created_by: str,
        owner_user_id: Optional[str],
        expires_at: datetime,
    ) -> None:
        from sqlalchemy import text  # noqa: PLC0415

        with self._engine.begin() as conn:
            conn.execute(
                text(
                    'INSERT INTO "pleiades"."registration_codes" (code_hash, created_by, owner_user_id, expires_at) '
                    "VALUES (:h, :by, CAST(:uid AS uuid), :exp)"
                ),
                {"h": code_hash, "by": created_by, "uid": owner_user_id, "exp": expires_at},
            )

    async def register(
        self,
        code_hash: str,
        worker_id: str,
        name: str,
        token_hash: str,
        os_name: Optional[str],
        now: datetime,
        sharing: Optional[str] = None,
    ) -> Optional[WorkerIdentity]:
        return await asyncio.to_thread(self._register, code_hash, worker_id, name, token_hash, os_name, now, sharing)

    def _register(
        self,
        code_hash: str,
        worker_id: str,
        name: str,
        token_hash: str,
        os_name: Optional[str],
        now: datetime,
        requested_sharing: Optional[str] = None,
    ) -> Optional[WorkerIdentity]:
        from sqlalchemy import text  # noqa: PLC0415

        with self._engine.begin() as conn:
            # The conditional UPDATE is the single-use guard: two requests with the same code
            # cannot both match the row.
            code = conn.execute(
                text(
                    'UPDATE "pleiades"."registration_codes" SET used_at = :now '
                    "WHERE code_hash = :h AND used_at IS NULL AND expires_at > :now "
                    "RETURNING owner_user_id::text AS owner_user_id"
                ),
                {"h": code_hash, "now": now},
            ).first()
            if code is None:
                return None
            owner = code.owner_user_id or None
            sharing = (requested_sharing or PRIVATE) if owner else SHARED
            conn.execute(
                text(
                    'INSERT INTO "pleiades"."workers" (id, name, token_hash, state, owner_user_id, sharing, os) '
                    "VALUES (:id, :name, :th, 'offline', CAST(:uid AS uuid), :sharing, :os)"
                ),
                {
                    "id": worker_id,
                    "name": name,
                    "th": token_hash,
                    "uid": owner,
                    "sharing": sharing,
                    "os": os_name,
                },
            )
            conn.execute(
                text('UPDATE "pleiades"."registration_codes" SET worker_id = :id WHERE code_hash = :h'),
                {"id": worker_id, "h": code_hash},
            )
        return WorkerIdentity(worker_id, name, sharing, "offline", owner)

    async def find_by_token_hash(
        self, token_hash: str, now: Optional[datetime] = None
    ) -> Optional[WorkerIdentity]:
        return await asyncio.to_thread(self._find, token_hash, now or datetime.now(timezone.utc))

    def _find(self, token_hash: str, now: datetime) -> Optional[WorkerIdentity]:
        from sqlalchemy import text  # noqa: PLC0415

        with self._engine.connect() as conn:
            row = conn.execute(
                text(
                    'SELECT id, name, sharing, state, owner_user_id::text AS owner_user_id, token_hash, '
                    'next_token_hash, token_expires_at, next_token_expires_at '
                    'FROM "pleiades"."workers" '
                    "WHERE (token_hash = :h OR next_token_hash = :h) AND state <> 'revoked'"
                ),
                {"h": token_hash},
            ).first()
        if row is None:
            return None
        slot = token_match(
            token_hash,
            token_hash=row.token_hash,
            next_token_hash=row.next_token_hash,
            token_expires_at=row.token_expires_at,
            next_token_expires_at=row.next_token_expires_at,
            now=now,
        )
        if slot is None:
            return None
        return WorkerIdentity(
            row.id, row.name, row.sharing, row.state, row.owner_user_id or None, slot == NEXT
        )

    async def rotate_token(
        self, worker_id: str, next_hash: str, overlap_ends_at: datetime, next_expires_at: Optional[datetime]
    ) -> tuple[bool, Optional[datetime]]:
        return await asyncio.to_thread(self._rotate, worker_id, next_hash, overlap_ends_at, next_expires_at)

    def _rotate(
        self, worker_id: str, next_hash: str, overlap_ends_at: datetime, next_expires_at: Optional[datetime]
    ) -> tuple[bool, Optional[datetime]]:
        from sqlalchemy import text  # noqa: PLC0415

        with self._engine.begin() as conn:
            row = conn.execute(
                text('SELECT token_expires_at FROM "pleiades"."workers" WHERE id = :id AND state <> \'revoked\' FOR UPDATE'),
                {"id": worker_id},
            ).first()
            if row is None:
                return False, None
            previous = row.token_expires_at
            ends = overlap_ends_at if previous is None else min(previous, overlap_ends_at)
            conn.execute(
                text(
                    'UPDATE "pleiades"."workers" SET next_token_hash = :nh, next_token_expires_at = :nexp, '
                    "token_expires_at = :ends WHERE id = :id"
                ),
                {"nh": next_hash, "nexp": next_expires_at, "ends": ends, "id": worker_id},
            )
        return True, previous

    async def promote_next_token(self, worker_id: str) -> bool:
        return await asyncio.to_thread(self._promote, worker_id)

    def _promote(self, worker_id: str) -> bool:
        from sqlalchemy import text  # noqa: PLC0415

        with self._engine.begin() as conn:
            row = conn.execute(
                text(
                    'UPDATE "pleiades"."workers" SET token_hash = next_token_hash, '
                    "token_expires_at = next_token_expires_at, next_token_hash = NULL, next_token_expires_at = NULL "
                    "WHERE id = :id AND state <> 'revoked' AND next_token_hash IS NOT NULL RETURNING id"
                ),
                {"id": worker_id},
            ).first()
        return row is not None

    async def cancel_rotation(self, worker_id: str, previous_expires_at: Optional[datetime]) -> None:
        await asyncio.to_thread(self._cancel, worker_id, previous_expires_at)

    def _cancel(self, worker_id: str, previous_expires_at: Optional[datetime]) -> None:
        from sqlalchemy import text  # noqa: PLC0415

        with self._engine.begin() as conn:
            conn.execute(
                text(
                    'UPDATE "pleiades"."workers" SET next_token_hash = NULL, next_token_expires_at = NULL, '
                    "token_expires_at = :prev WHERE id = :id AND state <> 'revoked'"
                ),
                {"prev": previous_expires_at, "id": worker_id},
            )

    async def set_token_expiry(self, worker_id: str, expires_at: Optional[datetime]) -> bool:
        return await asyncio.to_thread(self._set_expiry, worker_id, expires_at)

    def _set_expiry(self, worker_id: str, expires_at: Optional[datetime]) -> bool:
        from sqlalchemy import text  # noqa: PLC0415

        with self._engine.begin() as conn:
            row = conn.execute(
                text(
                    'UPDATE "pleiades"."workers" SET token_expires_at = :exp '
                    "WHERE id = :id AND state <> 'revoked' RETURNING id"
                ),
                {"exp": expires_at, "id": worker_id},
            ).first()
        return row is not None

    async def token_usable(self, worker_id: str, now: datetime) -> bool:
        return await asyncio.to_thread(self._usable, worker_id, now)

    def _usable(self, worker_id: str, now: datetime) -> bool:
        from sqlalchemy import text  # noqa: PLC0415

        with self._engine.connect() as conn:
            row = conn.execute(
                text(
                    'SELECT token_hash IS NOT NULL AND (token_expires_at IS NULL OR token_expires_at > :now) AS cur, '
                    'next_token_hash IS NOT NULL AND (next_token_expires_at IS NULL OR next_token_expires_at > :now) AS nxt '
                    'FROM "pleiades"."workers" WHERE id = :id AND state <> \'revoked\''
                ),
                {"now": now, "id": worker_id},
            ).first()
        return row is not None and bool(row.cur or row.nxt)

    async def set_sharing(self, worker_id: str, sharing: str) -> bool:
        return await asyncio.to_thread(self._set_sharing, worker_id, sharing)

    def _set_sharing(self, worker_id: str, sharing: str) -> bool:
        from sqlalchemy import text  # noqa: PLC0415

        with self._engine.begin() as conn:
            row = conn.execute(
                text(
                    'UPDATE "pleiades"."workers" SET sharing = :s '
                    "WHERE id = :id AND state <> 'revoked' AND owner_user_id IS NOT NULL RETURNING id"
                ),
                {"s": sharing, "id": worker_id},
            ).first()
        return row is not None

    async def revoke(self, worker_id: str) -> bool:
        return await asyncio.to_thread(self._revoke, worker_id)

    def _revoke(self, worker_id: str) -> bool:
        from sqlalchemy import text  # noqa: PLC0415

        with self._engine.begin() as conn:
            row = conn.execute(
                text(
                    'UPDATE "pleiades"."workers" SET state = \'revoked\', token_hash = NULL, next_token_hash = NULL, '
                    "token_expires_at = NULL, next_token_expires_at = NULL, pause_started_at = NULL, "
                    "pause_duration_seconds = NULL, paused_until = NULL, paused_by = NULL "
                    "WHERE id = :id AND state <> 'revoked' RETURNING id"
                ),
                {"id": worker_id},
            ).first()
            if row is None:
                return False
            # A revoked worker offers no models and holds no allocation.
            conn.execute(text('DELETE FROM "pleiades"."worker_models" WHERE worker_id = :id'), {"id": worker_id})
            conn.execute(text('DELETE FROM "pleiades"."worker_allocations" WHERE worker_id = :id'), {"id": worker_id})
        return True


# --- registry ----------------------------------------------------------------------------


def clean_name(raw: str) -> str:
    """Worker name: trimmed, single line, 1 to 100 characters. Raises ``InvalidWorkerName``."""
    name = " ".join(raw.split())
    if not name or len(name) > MAX_NAME or not name.isprintable():
        raise InvalidWorkerName("The worker name must have 1 to 100 printable characters.")
    return name


class WorkerRegistry:
    def __init__(
        self,
        store: WorkerStore,
        *,
        clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
    ) -> None:
        self._store = store
        self._clock = clock

    @classmethod
    def from_env(cls, env: Optional[Mapping[str, str]] = None) -> "WorkerRegistry":
        env = os.environ if env is None else env
        database_url = env.get("DATABASE_URL")
        if database_url:
            return cls(PostgresWorkerStore(database_url))
        logger.warning("DATABASE_URL is not set: worker registrations are kept in memory only")
        return cls(MemoryWorkerStore())

    async def create_code(
        self,
        created_by: str,
        *,
        owner_user_id: Optional[str] = None,
        ttl_seconds: int = DEFAULT_CODE_TTL_SECONDS,
    ) -> IssuedCode:
        """A personal code names its owner by ``owner_user_id`` (a UUID, else ``ValueError``). A code without it has no owner."""
        ttl = max(MIN_CODE_TTL_SECONDS, min(int(ttl_seconds), MAX_CODE_TTL_SECONDS))
        owner = canonical_user_id(owner_user_id) if owner_user_id else None
        code = new_code()
        expires_at = self._clock() + timedelta(seconds=ttl)
        await self._store.add_code(hash_secret(code), created_by, owner, expires_at)
        return IssuedCode(code, expires_at, owner)

    async def register(
        self, code: str, name: str, os_name: Optional[str] = None, sharing: Optional[str] = None
    ) -> Registration:
        """Exchange a registration code for a Worker_Token. The code is consumed on success only.

        ``sharing`` (``private`` or ``shared``) is the mode a personal worker starts with. It is ignored for a
        worker without an owner, which always serves the cluster.
        """
        if sharing is not None and sharing not in (PRIVATE, SHARED):
            raise InvalidSharing(SHARING_MESSAGE)
        clean = clean_name(name)
        token = new_token()
        worker = await self._store.register(
            hash_secret(code.strip()),
            str(uuid.uuid4()),
            clean,
            hash_secret(token),
            (os_name or "").strip()[:50] or None,
            self._clock(),
            sharing,
        )
        if worker is None:
            raise InvalidRegistrationCode(INVALID_CODE_MESSAGE)
        return Registration(worker, token)

    async def authenticate(self, token: Optional[str]) -> Optional[WorkerIdentity]:
        """The worker that owns ``token``, or ``None`` for an unknown or revoked token."""
        if not token or not token.startswith(TOKEN_PREFIX):
            return None
        return await self._store.find_by_token_hash(hash_secret(token), self._clock())

    async def unregister(self, worker: WorkerIdentity) -> bool:
        return await self._store.revoke(worker.id)

    async def rotate(
        self,
        worker_id: str,
        *,
        overlap: Optional[timedelta] = None,
        expires_in: Optional[timedelta] = None,
    ) -> Optional[Rotation]:
        """Start a rotation: a new token that works at once, while the current one works until the overlap ends.

        ``overlap`` defaults to ``PLEIADES_TOKEN_ROTATION_OVERLAP_HOURS``. ``expires_in`` is an optional lifetime of
        the new token. The new token becomes the only one when the worker connects with it (``promote``).
        Returns ``None`` for an unknown or revoked worker.
        """
        now = self._clock()
        ends = now + (overlap if overlap is not None else rotation_overlap())
        expires = None if expires_in is None else now + expires_in
        token = new_token()
        ok, previous = await self._store.rotate_token(worker_id, hash_secret(token), ends, expires)
        if not ok:
            return None
        return Rotation(worker_id, token, ends, expires, previous)

    async def cancel_rotation(self, rotation: Rotation) -> None:
        """Undo ``rotate`` when the token could not be delivered."""
        await self._store.cancel_rotation(rotation.worker_id, rotation.previous_expires_at)

    async def promote(self, worker: WorkerIdentity) -> bool:
        """The worker connected with its next token: the old token stops working."""
        return await self._store.promote_next_token(worker.id)

    async def set_token_expiry(self, worker_id: str, expires_at: Optional[datetime]) -> bool:
        """Set (or clear, with ``None``) the expiry of the current Worker_Token."""
        return await self._store.set_token_expiry(worker_id, expires_at)

    async def token_usable(self, worker_id: str) -> bool:
        """``False`` for a revoked worker or one whose tokens have all expired."""
        return await self._store.token_usable(worker_id, self._clock())

    async def revoke(self, worker_id: str) -> bool:
        """Revoke the token of a worker by id (the Admin removes it). ``False`` when it is unknown or already revoked."""
        return await self._store.revoke(worker_id)

    async def set_sharing(self, worker: WorkerIdentity, sharing: str) -> bool:
        """Change the sharing mode of a personal worker. ``False`` for a worker without an owner."""
        if sharing not in (PRIVATE, SHARED):
            raise InvalidSharing(SHARING_MESSAGE)
        return await self._store.set_sharing(worker.id, sharing)


# --- routes ------------------------------------------------------------------------------


class RegisterIn(BaseModel):
    code: str = Field(min_length=1, max_length=200)
    name: str = Field(min_length=1, max_length=400)
    os: Optional[str] = Field(default=None, max_length=100)
    sharing: Optional[Literal["private", "shared"]] = None


class CodeIn(BaseModel):
    ttl_seconds: int = Field(default=DEFAULT_CODE_TTL_SECONDS, ge=MIN_CODE_TTL_SECONDS, le=MAX_CODE_TTL_SECONDS)


AdminDependency = Callable[..., Any]


def bearer_token(request: Request) -> Optional[str]:
    header = request.headers.get("authorization", "")
    scheme, _, value = header.partition(" ")
    return value.strip() if scheme.lower() == "bearer" and value.strip() else None


def worker_dependency(registry: WorkerRegistry) -> Callable[[Request], Awaitable[WorkerIdentity]]:
    """FastAPI dependency: the worker that owns the Bearer Worker_Token, or 401."""

    async def require_worker(request: Request) -> WorkerIdentity:
        worker = await registry.authenticate(bearer_token(request))
        if worker is None:
            raise HTTPException(401, detail={"code": "invalid_token", "message": "Invalid worker token."})
        return worker

    return require_worker


def build_router(
    registry: WorkerRegistry,
    *,
    admin_dependency: Optional[AdminDependency] = None,
    audit: AuditSink = log_sink,
    identities: Optional[IdentityStore] = None,
) -> APIRouter:
    """Worker routes (port 4001) and the administrator route that issues registration codes (port 4443)."""
    if admin_dependency is None:
        from server.auth.ip_allowlist import _default_admin_dependency  # noqa: PLC0415

        admin_dependency = _default_admin_dependency()
    require_admin = admin_dependency
    require_worker = worker_dependency(registry)
    router = APIRouter(tags=["pleiades"])

    def origin(request: Request) -> str:
        return request.client.host if request.client else ""

    @router.post(f"{WORKER_ROUTE_PREFIX}/register", status_code=201)
    async def register(body: RegisterIn, request: Request) -> dict[str, Any]:
        try:
            result = await registry.register(body.code, body.name, body.os, body.sharing)
        except InvalidWorkerName as exc:
            raise HTTPException(400, detail={"code": "invalid_request", "message": str(exc)}) from None
        except InvalidRegistrationCode:
            await audit(AuditEvent("anonymous", "worker.register", "-", origin(request), "failure"))
            raise HTTPException(401, detail={"code": "invalid_token", "message": INVALID_CODE_MESSAGE}) from None
        worker = result.worker
        await audit(
            AuditEvent(worker.owner_user_id or "administrator", "worker.register", worker.id, origin(request), "success")
        )
        return {
            "worker_id": worker.id,
            "name": worker.name,
            "token": result.token,
            "sharing": worker.sharing,
            "owner_user_id": worker.owner_user_id,
            # A label read from the identity store for the worker CLI; it decides nothing.
            "owner_email": await owner_label(identities, worker.owner_user_id),
        }

    @router.post(f"{WORKER_ROUTE_PREFIX}/unregister")
    async def unregister(request: Request, worker: WorkerIdentity = Depends(require_worker)) -> dict[str, Any]:
        await registry.unregister(worker)
        await audit(AuditEvent(worker.owner_user_id or "worker", "worker.unregister", worker.id, origin(request), "success"))
        return {"worker_id": worker.id, "revoked": True}

    @router.post(f"{ADMIN_ROUTE_PREFIX}/registration-codes", status_code=201)
    async def create_code(
        request: Request, body: Optional[CodeIn] = None, actor: str = Depends(require_admin)
    ) -> dict[str, Any]:
        ttl = body.ttl_seconds if body else DEFAULT_CODE_TTL_SECONDS
        issued = await registry.create_code(actor, ttl_seconds=ttl)
        await audit(
            AuditEvent(actor, "registration_code.create", "-", origin(request), "success", {"ttl_seconds": ttl})
        )
        return {"code": issued.code, "expires_at": issued.expires_at.isoformat()}

    return router
