"""Quota limits and ``GET /v1/pleiades/quota``.

* Default limits per window come from the environment (``PLEIADES_QUOTA_5H_TOKENS``, ``PLEIADES_QUOTA_WEEK_TOKENS``
  and ``PLEIADES_QUOTA_MONTH_TOKENS``, in weighted tokens). A window with no value has no limit.
* ``quota_overrides`` holds the limits an administrator sets for one user (keyed by ``user_id``). An override that leaves a window
  empty keeps the default for that window.
* ``QuotaService.status`` joins the usage of ``UsageLedger.window_totals`` with the limits.

The module does not import the gateway, so it can be tested alone.
"""

from __future__ import annotations

import asyncio
import logging
import os
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable, Mapping, Optional, Protocol

from server.quotas.ledger import WINDOWS, UsageLedger, window_starts

logger = logging.getLogger(__name__)

ENV_NAMES: dict[str, str] = {
    "5h": "PLEIADES_QUOTA_5H_TOKENS",
    "week": "PLEIADES_QUOTA_WEEK_TOKENS",
    "month": "PLEIADES_QUOTA_MONTH_TOKENS",
}
COLUMNS: dict[str, str] = {"5h": "limit_5h", "week": "limit_week", "month": "limit_month"}

Limits = dict[str, Optional[float]]


def _parse_limit(name: str, raw: Optional[str]) -> Optional[float]:
    if raw is None or not raw.strip():
        return None
    try:
        value = float(raw)
    except ValueError:
        raise ValueError(f"{name} must be a number of weighted tokens") from None
    if value != value or value < 0 or value == float("inf"):
        raise ValueError(f"{name} must be a finite number that is not negative")
    return value


def default_limits(env: Optional[Mapping[str, str]] = None) -> Limits:
    """Default limit of each window from the environment. ``None`` means no limit."""
    env = os.environ if env is None else env
    return {window: _parse_limit(name, env.get(name)) for window, name in ENV_NAMES.items()}


def _key(user_id: str) -> str:
    """Store key of a user: the User_Id in lower case. The e-mail is never a key."""
    return user_id.strip().lower()


def _checked(limits: Mapping[str, Optional[float]]) -> Limits:
    unknown = set(limits) - set(WINDOWS)
    if unknown:
        raise ValueError(f"unknown window: {sorted(unknown)[0]}")
    out: Limits = {}
    for window in WINDOWS:
        value = limits.get(window)
        if value is not None and (value != value or value < 0 or value == float("inf")):
            raise ValueError(f"limit of {window} must be a finite number that is not negative")
        out[window] = None if value is None else float(value)
    return out


class OverrideStore(Protocol):
    async def get(self, user_id: str) -> Optional[Limits]: ...

    async def set(self, user_id: str, limits: Mapping[str, Optional[float]], updated_by: str) -> None: ...

    async def delete(self, user_id: str) -> bool: ...


class MemoryOverrideStore:
    """In-process store, for tests and for a gateway started without a database."""

    def __init__(self) -> None:
        self._rows: dict[str, Limits] = {}

    async def get(self, user_id: str) -> Optional[Limits]:
        row = self._rows.get(_key(user_id))
        return dict(row) if row is not None else None

    async def set(self, user_id: str, limits: Mapping[str, Optional[float]], updated_by: str) -> None:
        self._rows[_key(user_id)] = _checked(limits)

    async def delete(self, user_id: str) -> bool:
        return self._rows.pop(_key(user_id), None) is not None


class PostgresOverrideStore:
    """``pleiades.quota_overrides`` through SQLAlchemy and psycopg, run in a worker thread."""

    def __init__(self, database_url: str) -> None:
        from sqlalchemy import create_engine  # noqa: PLC0415

        from server.database import sqlalchemy_url  # noqa: PLC0415

        self._engine = create_engine(sqlalchemy_url(database_url), pool_pre_ping=True, pool_size=1, max_overflow=0)

    async def get(self, user_id: str) -> Optional[Limits]:
        return await asyncio.to_thread(self._get, user_id)

    def _get(self, user_id: str) -> Optional[Limits]:
        from sqlalchemy import text  # noqa: PLC0415

        with self._engine.connect() as conn:
            row = conn.execute(
                text(
                    'SELECT limit_5h, limit_week, limit_month FROM "pleiades"."quota_overrides" WHERE user_id = CAST(:user_id AS uuid)'
                ),
                {"user_id": _key(user_id)},
            ).first()
        if row is None:
            return None
        return {
            window: None if value is None else float(value)
            for window, value in zip(WINDOWS, (row.limit_5h, row.limit_week, row.limit_month))
        }

    async def set(self, user_id: str, limits: Mapping[str, Optional[float]], updated_by: str) -> None:
        await asyncio.to_thread(self._set, user_id, _checked(limits), updated_by)

    def _set(self, user_id: str, limits: Limits, updated_by: str) -> None:
        from sqlalchemy import text  # noqa: PLC0415

        params = {
            "user_id": _key(user_id),
            "label": _key(user_id),
            "l5h": limits["5h"],
            "lweek": limits["week"],
            "lmonth": limits["month"],
            "by": updated_by,
        }
        with self._engine.begin() as conn:
            # One row per user_id. Until migration 0013 moves the primary key, the table still has the e-mail
            # key, so the row is updated by user_id first and inserted otherwise (the e-mail column holds the
            # User_Id text as a placeholder label). The advisory lock keeps two writers from inserting twice.
            conn.execute(text("SELECT pg_advisory_xact_lock(hashtext(:label))"), params)
            updated = conn.execute(
                text(
                    'UPDATE "pleiades"."quota_overrides" SET limit_5h = :l5h, limit_week = :lweek, '
                    "limit_month = :lmonth, updated_by = :by, updated_at = now() "
                    "WHERE user_id = CAST(:user_id AS uuid)"
                ),
                params,
            )
            if updated.rowcount == 0:
                conn.execute(
                    text(
                        'INSERT INTO "pleiades"."quota_overrides" '
                        "(email, user_id, limit_5h, limit_week, limit_month, updated_by, updated_at) "
                        "VALUES (:label, CAST(:user_id AS uuid), :l5h, :lweek, :lmonth, :by, now())"
                    ),
                    params,
                )
    async def delete(self, user_id: str) -> bool:
        return await asyncio.to_thread(self._delete, user_id)

    def _delete(self, user_id: str) -> bool:
        from sqlalchemy import text  # noqa: PLC0415

        with self._engine.begin() as conn:
            result = conn.execute(
                text('DELETE FROM "pleiades"."quota_overrides" WHERE user_id = CAST(:user_id AS uuid)'), {"user_id": _key(user_id)}
            )
        return result.rowcount > 0


@dataclass(frozen=True)
class WindowStatus:
    used: float
    limit: Optional[float]
    window_start: datetime

    @property
    def remaining(self) -> Optional[float]:
        return None if self.limit is None else max(self.limit - self.used, 0.0)

    @property
    def exceeded(self) -> bool:
        return self.limit is not None and self.used >= self.limit


class QuotaService:
    def __init__(
        self,
        ledger: UsageLedger,
        overrides: OverrideStore,
        defaults: Optional[Mapping[str, Optional[float]]] = None,
        clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
    ) -> None:
        self._ledger = ledger
        self._overrides = overrides
        self._defaults = _checked(default_limits() if defaults is None else defaults)
        self._clock = clock

    @property
    def defaults(self) -> Limits:
        return dict(self._defaults)

    async def limits_for(self, user_id: str) -> Limits:
        """Limit of each window for a user: the override where it has a value, else the default."""
        override = await self._overrides.get(user_id)
        if override is None:
            return dict(self._defaults)
        return {window: override[window] if override[window] is not None else self._defaults[window] for window in WINDOWS}

    async def status(self, user_id: str, now: Optional[datetime] = None) -> dict[str, WindowStatus]:
        now = now or self._clock()
        used = await self._ledger.window_totals(user_id, now)
        limits = await self.limits_for(user_id)
        starts = window_starts(now, self._ledger.zone)
        return {window: WindowStatus(used[window], limits[window], starts[window]) for window in WINDOWS}

    async def response(
        self, user_id: str, now: Optional[datetime] = None, email: Optional[str] = None
    ) -> dict[str, Any]:
        """Body of ``GET /v1/pleiades/quota``. ``email`` is only echoed as a label, never used for lookup."""
        statuses = await self.status(user_id, now)
        return {
            "user_id": _key(user_id),
            "email": email,
            "unit": "weighted_tokens",
            "timezone": str(self._ledger.zone),
            "windows": {
                window: {
                    "used": s.used,
                    "limit": s.limit,
                    "remaining": s.remaining,
                    "exceeded": s.exceeded,
                    "window_start": s.window_start.astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
                }
                for window, s in statuses.items()
            },
        }


Authenticate = Callable[[Any, str], Awaitable[Any]]


class QuotaRouteMiddleware:
    """Answers ``GET /v1/pleiades/quota`` with the use and the limit of the caller in each window.

    Authentication is the one of the client listener (``authenticate(request, api_key)``), so a personal key and
    the service key with the identity headers both work. The user is always the User_Id the token names.
    """

    PATH = "/v1/pleiades/quota"

    def __init__(self, app: Any, quota: QuotaService, authenticate: Authenticate) -> None:
        self.app = app
        self.quota = quota
        self.authenticate = authenticate

    async def __call__(self, scope: dict, receive: Callable, send: Callable) -> None:
        if scope["type"] != "http" or scope.get("method") != "GET" or scope.get("path") != self.PATH:
            await self.app(scope, receive, send)
            return
        from starlette.requests import Request  # noqa: PLC0415
        from starlette.responses import JSONResponse  # noqa: PLC0415

        from server.auth.key_status import AuthError  # noqa: PLC0415
        from server.errors import error_response  # noqa: PLC0415

        request = Request(scope, receive)
        try:
            key = request.headers.get("authorization") or request.headers.get("x-api-key") or ""
            token = await self.authenticate(request, key)
            user_id = getattr(token, "user_id", None) or ""
            if not user_id:
                raise AuthError("invalid_token")
            email = getattr(token, "user_email", None)
            response: Any = JSONResponse(
                await self.quota.response(user_id, email=email), headers={"cache-control": "no-store"}
            )
        except AuthError as error:
            response = error_response(error.code, error.message, chat=False)
        except Exception:  # noqa: BLE001
            logger.exception("quota status failed")
            response = error_response("internal_error", "Internal server error.", chat=False)
        await response(scope, receive, send)
