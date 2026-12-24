"""The audit log: audit events and the append-only ``audit_log`` table.

Every administrative action becomes an ``AuditEvent``. ``PostgresAuditLog`` is the sink that stores it in
``pleiades.audit_log``; the table refuses ``UPDATE``, ``DELETE`` and ``TRUNCATE`` in the database itself.
An event holds who, the action, the target, the origin and the result. Its ``details`` never keep secrets or
request content: ``clean_details`` hides sensitive keys and secret-looking values before anything is stored.

The module does not import the gateway, so it can be tested alone.
"""

from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any, Awaitable, Callable, Mapping, Optional, Sequence

logger = logging.getLogger(__name__)

MAX_TEXT = 500
MAX_DETAIL_ITEMS = 50
MAX_QUERY_LIMIT = 500


@dataclass(frozen=True)
class AuditEvent:
    """One administrative action. ``details`` must never hold secrets or prompt content."""

    actor: str
    action: str
    target: str
    origin_ip: str
    result: str = "success"
    details: Mapping[str, Any] = field(default_factory=dict)


AuditSink = Callable[[AuditEvent], Awaitable[None]]


@dataclass(frozen=True)
class AuditRecord:
    """A stored row of the audit log."""

    id: int
    at: datetime
    actor: str
    action: str
    target: str
    origin_ip: str
    result: str
    details: Mapping[str, Any]


def _clip(value: str) -> str:
    return value if len(value) <= MAX_TEXT else value[:MAX_TEXT] + "..."


def _scalar(value: Any) -> Any:
    if value is None or isinstance(value, (bool, int)):
        return value
    if isinstance(value, float):
        return value if value == value and value not in (float("inf"), float("-inf")) else None
    return _clip(str(value))


def clean_details(details: Optional[Mapping[str, Any]]) -> dict[str, Any]:
    """Details that are safe to store: sensitive keys hidden, secrets scrubbed, only flat JSON values, bounded size."""
    from server.privacy.log_filter import redact_value  # noqa: PLC0415

    if not details:
        return {}
    redacted = redact_value(dict(details))
    out: dict[str, Any] = {}
    for key, value in list(redacted.items())[:MAX_DETAIL_ITEMS]:
        if isinstance(value, Mapping):
            value = {str(k): _scalar(v) for k, v in list(value.items())[:MAX_DETAIL_ITEMS]}
        elif isinstance(value, (list, tuple, set, frozenset)):
            value = [_scalar(v) for v in list(value)[:MAX_DETAIL_ITEMS]]
        else:
            value = _scalar(value)
        out[_clip(str(key))] = value
    return out


async def log_sink(event: AuditEvent) -> None:
    """Sink that only writes a log line, for tests and for a gateway started without a database."""
    logger.info(
        "audit actor=%s action=%s target=%s origin=%s result=%s",
        event.actor,
        event.action,
        event.target,
        event.origin_ip,
        event.result,
    )


class MemoryAuditLog:
    """In-process sink that keeps the events, for tests."""

    def __init__(self) -> None:
        self.events: list[AuditEvent] = []

    async def __call__(self, event: AuditEvent) -> None:
        self.events.append(
            AuditEvent(event.actor, event.action, event.target, event.origin_ip, event.result, clean_details(event.details))
        )


class PostgresAuditLog:
    """``pleiades.audit_log`` through SQLAlchemy, run in a worker thread. Callable as an ``AuditSink``.

    A failed write is logged and not raised: the action it describes has already happened, and the caller must
    still answer. The log line carries the action, the actor and the target, so the gap is visible.
    """

    def __init__(self, database_url: str) -> None:
        from sqlalchemy import create_engine  # noqa: PLC0415

        from server.database import sqlalchemy_url  # noqa: PLC0415

        self._engine = create_engine(sqlalchemy_url(database_url), pool_pre_ping=True, pool_size=2, max_overflow=0)

    async def __call__(self, event: AuditEvent) -> None:
        try:
            await self.record(event)
        except Exception:  # noqa: BLE001
            logger.exception(
                "audit event could not be stored actor=%s action=%s target=%s", event.actor, event.action, event.target
            )
            await log_sink(event)

    async def record(self, event: AuditEvent) -> None:
        """Store one event. Raises when the database refuses it."""
        await asyncio.to_thread(self._record, event)

    def _record(self, event: AuditEvent) -> None:
        from sqlalchemy import text  # noqa: PLC0415

        with self._engine.begin() as conn:
            conn.execute(
                text(
                    'INSERT INTO "pleiades"."audit_log" (actor, action, target, origin_ip, result, details) '
                    "VALUES (:actor, :action, :target, :origin, :result, CAST(:details AS jsonb))"
                ),
                {
                    "actor": _clip(event.actor or "-"),
                    "action": _clip(event.action),
                    "target": _clip(event.target or ""),
                    "origin": _clip(event.origin_ip or ""),
                    "result": _clip(event.result or "success"),
                    "details": json.dumps(clean_details(event.details)),
                },
            )

    async def query(
        self,
        *,
        actor: Optional[str] = None,
        action: Optional[str] = None,
        since: Optional[datetime] = None,
        until: Optional[datetime] = None,
        limit: int = 100,
        target: Optional[str] = None,
        actions: Optional[Sequence[str]] = None,
    ) -> Sequence[AuditRecord]:
        """Newest first, filtered by person, action, period, target and a set of actions."""
        return await asyncio.to_thread(self._query, actor, action, since, until, limit, target, tuple(actions or ()))

    def _query(
        self,
        actor: Optional[str],
        action: Optional[str],
        since: Optional[datetime],
        until: Optional[datetime],
        limit: int,
        target: Optional[str] = None,
        actions: Sequence[str] = (),
    ) -> Sequence[AuditRecord]:
        from sqlalchemy import text  # noqa: PLC0415

        clauses, params = [], {"limit": max(1, min(int(limit), MAX_QUERY_LIMIT))}
        if actor:
            clauses.append("actor = :actor")
            params["actor"] = actor
        if action:
            clauses.append("action = :action")
            params["action"] = action
        if target:
            clauses.append("target = :target")
            params["target"] = target
        if actions:
            clauses.append("action = ANY(:actions)")
            params["actions"] = list(actions)
        if since:
            clauses.append("at >= :since")
            params["since"] = since
        if until:
            clauses.append("at < :until")
            params["until"] = until
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        with self._engine.connect() as conn:
            rows = conn.execute(
                text(
                    'SELECT id, at, actor, action, target, origin_ip, result, details FROM "pleiades"."audit_log" '
                    f"{where} ORDER BY at DESC, id DESC LIMIT :limit"
                ),
                params,
            ).all()
        return [AuditRecord(r.id, r.at, r.actor, r.action, r.target, r.origin_ip, r.result, r.details) for r in rows]
