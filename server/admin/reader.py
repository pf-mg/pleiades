"""Read side of the panel: workers, jobs, measurements, usage and Auto choices from the ``pleiades`` schema.

Every method returns plain JSON-ready dictionaries (numbers as ``float``, times as ISO 8601 strings). Nothing here
returns the payload of a job, a prompt or a secret: a job row carries its metadata only, and a worker row carries
no token hash.

The module does not import the gateway, so it can be tested alone.
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from typing import Any, Optional, Protocol, Sequence
from zoneinfo import ZoneInfo

from server.admin import usage_query as uq
from server.admin.overview_queries import OverviewQueries
from server.quotas.ledger import timezone_from_env

JOB_STATES = ("queued", "leased", "running", "preempted", "done", "failed", "max_retries_exceeded", "cancelled")
ACTIVE_JOB_STATES = ("leased", "running")
MAX_JOBS = 200
MAX_BENCHMARK_ROWS = 2000


class PanelReader(Protocol):
    async def workers(self, local_since: datetime) -> list[dict[str, Any]]: ...

    async def worker(self, worker_id: str, local_since: datetime) -> Optional[dict[str, Any]]: ...

    async def safety_events(self, worker_id: str, limit: int) -> Optional[list[dict[str, Any]]]: ...
    async def worker_jobs(self, worker_id: str, limit: int) -> list[dict[str, Any]]: ...

    async def jobs(self, state: Optional[str], limit: int) -> list[dict[str, Any]]: ...

    async def benchmarks(self, model: Optional[str], worker_id: Optional[str]) -> list[dict[str, Any]]: ...

    async def owner_labels(self, user_ids: Sequence[str]) -> dict[str, str]: ...

    async def quota_users(self, since: datetime) -> list[dict[str, Any]]: ...

    async def local_usage(self, since: datetime) -> list[dict[str, Any]]: ...

    async def auto_choices(self, since: datetime) -> list[dict[str, Any]]: ...

    async def identities_page(self, f: uq.UsageFilter, now: Optional[datetime] = None) -> tuple[list[dict[str, Any]], int]: ...

    async def usage_series(self, f: uq.UsageFilter, now: Optional[datetime] = None) -> list[dict[str, Any]]: ...

    async def usage_by_model(self, f: uq.UsageFilter, now: Optional[datetime] = None) -> list[dict[str, Any]]: ...

    async def usage_top(self, f: uq.UsageFilter, limit: int = uq.DEFAULT_TOP, now: Optional[datetime] = None) -> list[dict[str, Any]]: ...

    async def usage_summary(self, f: uq.UsageFilter, now: Optional[datetime] = None) -> dict[str, Any]: ...

    async def usage_export(self, f: uq.UsageFilter, now: Optional[datetime] = None) -> list[dict[str, Any]]: ...

    async def alias_groups(self) -> dict[str, list[dict[str, str]]]: ...

    async def identity_detail(self, user_id: str) -> Optional[dict[str, Any]]: ...

    async def in_flight(self, user_id: str, now: Optional[datetime] = None) -> dict[str, Any]: ...


def iso(value: Any) -> Optional[str]:
    return value.isoformat() if isinstance(value, datetime) else None


def number(value: Any) -> Optional[float]:
    return None if value is None else float(value)


class PostgresPanelReader(OverviewQueries):
    """Read-only queries on the ``pleiades`` schema, run in a worker thread.

    The Cluster page queries (``overview_*`` and ``chart_*``) are in ``server.admin.overview_queries``.
    """

    def __init__(self, database_url: str, zone: Optional[ZoneInfo] = None) -> None:
        from sqlalchemy import create_engine  # noqa: PLC0415

        from server.database import sqlalchemy_url  # noqa: PLC0415

        self._engine = create_engine(sqlalchemy_url(database_url), pool_pre_ping=True, pool_size=1, max_overflow=2)
        self._zone = zone or timezone_from_env()

    @property
    def zone(self) -> ZoneInfo:
        return self._zone

    def dispose(self) -> None:
        self._engine.dispose()

    # -- workers --

    async def workers(self, local_since: datetime) -> list[dict[str, Any]]:
        return await asyncio.to_thread(self._workers, local_since, None)

    async def worker(self, worker_id: str, local_since: datetime) -> Optional[dict[str, Any]]:
        """One worker row, revoked or not, or ``None`` for an unknown id."""
        rows = await asyncio.to_thread(self._workers, local_since, worker_id)
        return rows[0] if rows else None

    def _workers(self, local_since: datetime, worker_id: Optional[str]) -> list[dict[str, Any]]:
        from sqlalchemy import text  # noqa: PLC0415

        where = "WHERE w.id = :worker_id" if worker_id is not None else "WHERE w.state <> 'revoked'"
        own = {"worker_id": worker_id} if worker_id is not None else {}
        scoped = "WHERE worker_id = :worker_id " if worker_id is not None else ""
        with self._engine.connect() as conn:
            rows = conn.execute(
                text(
                    'SELECT w.id, w.name, w.state, w.last_heartbeat_at, w.hardware, w.security, w.mode, '
                    'w.owner_user_id::text AS owner_user_id, i.email AS owner_email, w.sharing, w.os, w.created_at, '
                    'w.agent_version, w.update_state, w.pause_started_at, w.pause_duration_seconds, w.paused_until, '
                    'w.paused_by, w.safety_state, w.safety_updated_at '
                    'FROM "pleiades"."workers" w LEFT JOIN "pleiades"."identities" i ON i.user_id = w.owner_user_id '
                    f"{where} ORDER BY lower(w.name), w.id"
                ),
                own,
            ).all()
            models: dict[str, list[dict[str, Any]]] = {}
            for r in conn.execute(
                text(
                    "SELECT worker_id, model, runtime, loaded, max_concurrency, fit_status, fit_reason, "
                    "required_vram_gb, usable_vram_gb, gpu_residency, fit_checked_at "
                    f'FROM "pleiades"."worker_models" {scoped}ORDER BY model, runtime'
                ),
                own,
            ):
                models.setdefault(r.worker_id, []).append(
                    {
                        "model": r.model,
                        "runtime": r.runtime,
                        "loaded": r.loaded,
                        "max_concurrency": r.max_concurrency,
                        "fit_status": r.fit_status,
                        "fit_reason": r.fit_reason,
                        "required_vram_gb": number(r.required_vram_gb),
                        "usable_vram_gb": number(r.usable_vram_gb),
                        "gpu_residency": number(r.gpu_residency),
                        "fit_checked_at": iso(r.fit_checked_at),
                    }
                )
            active = {
                r.worker_id: int(r.n)
                for r in conn.execute(
                    text(
                        'SELECT worker_id, count(*) AS n FROM "pleiades"."jobs" '
                        "WHERE state IN ('leased', 'running') AND worker_id IS NOT NULL "
                        + ("AND worker_id = :worker_id " if worker_id is not None else "")
                        + "GROUP BY worker_id"
                    ),
                    own,
                )
            }
            local = {
                r.worker_id: {
                    "requests": int(r.requests),
                    "input_tokens": int(r.input_tokens),
                    "output_tokens": int(r.output_tokens),
                }
                for r in conn.execute(
                    text(
                        'SELECT worker_id, count(*) AS requests, COALESCE(sum(input_tokens), 0) AS input_tokens, '
                        'COALESCE(sum(output_tokens), 0) AS output_tokens FROM "pleiades"."usage" '
                        "WHERE local AND worker_id IS NOT NULL AND at >= :since "
                        + ("AND worker_id = :worker_id " if worker_id is not None else "")
                        + "GROUP BY worker_id"
                    ),
                    {"since": local_since, **own},
                )
            }
        out = []
        for r in rows:
            worker_models = models.get(r.id, [])
            out.append(
                {
                    "id": r.id,
                    "name": r.name,
                    "state": r.state,
                    "last_heartbeat_at": iso(r.last_heartbeat_at),
                    "hardware": r.hardware or {},
                    "security": r.security or {},
                    "mode": r.mode,
                    "owner_user_id": r.owner_user_id,
                    "owner_email": r.owner_email,
                    "sharing": r.sharing,
                    "os": r.os,
                    "created_at": iso(r.created_at),
                    "agent_version": r.agent_version,
                    "update_state": r.update_state,
                    "pause_started_at": iso(r.pause_started_at),
                    "pause_duration_seconds": r.pause_duration_seconds,
                    "paused_until": iso(r.paused_until),
                    "paused_by": r.paused_by,
                    "safety_state": r.safety_state,
                    "safety_updated_at": iso(r.safety_updated_at),
                    "models": worker_models,
                    "active_jobs": active.get(r.id, 0),
                    "capacity": sum(m["max_concurrency"] for m in worker_models if m["loaded"]),
                    "local_usage": local.get(r.id, {"requests": 0, "input_tokens": 0, "output_tokens": 0}),
                }
            )
        return out

    # -- safety events --
    async def safety_events(self, worker_id: str, limit: int) -> Optional[list[dict[str, Any]]]:
        """The latest safety events of one worker, newest first, or ``None`` for an unknown worker."""
        return await asyncio.to_thread(self._safety_events, worker_id, max(1, min(int(limit), 200)))

    def _safety_events(self, worker_id: str, limit: int) -> Optional[list[dict[str, Any]]]:
        from sqlalchemy import text  # noqa: PLC0415

        with self._engine.connect() as conn:
            known = conn.execute(text('SELECT 1 FROM "pleiades"."workers" WHERE id = :id'), {"id": worker_id}).first()
            if known is None:
                return None
            rows = conn.execute(
                text(
                    'SELECT id, kind, model, detail, created_at FROM "pleiades"."worker_safety_events" '
                    "WHERE worker_id = :id ORDER BY created_at DESC, id DESC LIMIT :limit"
                ),
                {"id": worker_id, "limit": limit},
            ).all()
        return [
            {"id": r.id, "kind": r.kind, "model": r.model, "detail": r.detail or {}, "created_at": iso(r.created_at)}
            for r in rows
        ]
    # -- jobs --

    async def jobs(self, state: Optional[str], limit: int) -> list[dict[str, Any]]:
        return await asyncio.to_thread(self._jobs, state, max(1, min(int(limit), MAX_JOBS)), None)

    async def worker_jobs(self, worker_id: str, limit: int) -> list[dict[str, Any]]:
        """The latest jobs of one worker, newest first."""
        return await asyncio.to_thread(self._jobs, None, max(1, min(int(limit), MAX_JOBS)), worker_id)

    def _jobs(self, state: Optional[str], limit: int, worker_id: Optional[str]) -> list[dict[str, Any]]:
        from sqlalchemy import text  # noqa: PLC0415

        clauses = (["j.state = :state"] if state else []) + (["j.worker_id = :worker_id"] if worker_id else [])
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        with self._engine.connect() as conn:
            rows = conn.execute(
                text(
                    "SELECT j.id, j.user_id::text AS user_id, i.email, j.model, j.state, j.priority, j.attempt, "
                    "j.worker_id, j.stream, j.created_at, j.started_at, j.finished_at, j.error_code "
                    'FROM "pleiades"."jobs" j LEFT JOIN "pleiades"."identities" i ON i.user_id = j.user_id '
                    f"{where} ORDER BY j.created_at DESC, j.id LIMIT :limit"
                ),
                {"state": state, "worker_id": worker_id, "limit": limit},
            ).all()
        return [
            {
                "id": r.id,
                "user_id": r.user_id,
                "email": r.email,
                "model": r.model,
                "state": r.state,
                "priority": r.priority,
                "attempt": r.attempt,
                "worker_id": r.worker_id,
                "stream": r.stream,
                "created_at": iso(r.created_at),
                "started_at": iso(r.started_at),
                "finished_at": iso(r.finished_at),
                "error_code": r.error_code,
            }
            for r in rows
        ]

    # -- measurements --

    async def benchmarks(self, model: Optional[str], worker_id: Optional[str]) -> list[dict[str, Any]]:
        return await asyncio.to_thread(self._benchmarks, model, worker_id)

    def _benchmarks(self, model: Optional[str], worker_id: Optional[str]) -> list[dict[str, Any]]:
        """The latest measurement of each model, runtime and concurrency level, on each worker."""
        from sqlalchemy import text  # noqa: PLC0415

        clauses, params = [], {"limit": MAX_BENCHMARK_ROWS}
        if model:
            clauses.append("b.model = :model")
            params["model"] = model
        if worker_id:
            clauses.append("b.worker_id = :worker")
            params["worker"] = worker_id
        where = f"WHERE {' AND '.join(clauses)}" if clauses else ""
        with self._engine.connect() as conn:
            rows = conn.execute(
                text(
                    "SELECT DISTINCT ON (b.worker_id, b.model, b.runtime, b.concurrency) b.worker_id, "
                    "COALESCE(w.name, b.worker_id) AS worker_name, b.model, b.runtime, b.concurrency, "
                    "b.tokens_per_second, b.ttft_p50_ms, b.ttft_p95_ms, b.peak_vram_gb, b.fits, b.at "
                    'FROM "pleiades"."model_benchmarks" b LEFT JOIN "pleiades"."workers" w ON w.id = b.worker_id '
                    f"{where} ORDER BY b.worker_id, b.model, b.runtime, b.concurrency, b.at DESC LIMIT :limit"
                ),
                params,
            ).all()
        return [
            {
                "worker_id": r.worker_id,
                "worker_name": r.worker_name,
                "model": r.model,
                "runtime": r.runtime,
                "concurrency": r.concurrency,
                "tokens_per_second": number(r.tokens_per_second),
                "ttft_p50_ms": number(r.ttft_p50_ms),
                "ttft_p95_ms": number(r.ttft_p95_ms),
                "peak_vram_gb": number(r.peak_vram_gb),
                "fits": r.fits,
                "at": iso(r.at),
            }
            for r in rows
        ]

    # -- labels --

    async def owner_labels(self, user_ids: Sequence[str]) -> dict[str, str]:
        """The e-mail label of each User_Id the identity store knows. A label is only shown, it decides nothing."""
        ids = sorted({u for u in user_ids if u})
        return await asyncio.to_thread(self._owner_labels, ids) if ids else {}

    def _owner_labels(self, ids: list[str]) -> dict[str, str]:
        from sqlalchemy import text  # noqa: PLC0415

        with self._engine.connect() as conn:
            rows = conn.execute(
                text(
                    'SELECT user_id::text AS user_id, email FROM "pleiades"."identities" '
                    "WHERE user_id = ANY(CAST(:ids AS uuid[]))"
                ),
                {"ids": ids},
            )
            return {r.user_id: r.email for r in rows}

    # -- quotas --

    async def quota_users(self, since: datetime) -> list[dict[str, Any]]:
        return await asyncio.to_thread(self._quota_users, since)

    def _quota_users(self, since: datetime) -> list[dict[str, Any]]:
        from sqlalchemy import text  # noqa: PLC0415

        with self._engine.connect() as conn:
            rows = conn.execute(
                text(
                    'SELECT u.user_id::text AS user_id, (array_agg(lower(u.email) ORDER BY u.at DESC))[1] AS email '
                    'FROM "pleiades"."usage" u WHERE u.at >= :since AND u.user_id IS NOT NULL GROUP BY u.user_id '
                    'UNION SELECT o.user_id::text, NULL FROM "pleiades"."quota_overrides" o '
                    "WHERE o.user_id IS NOT NULL AND o.user_id NOT IN "
                    '(SELECT user_id FROM "pleiades"."usage" WHERE at >= :since AND user_id IS NOT NULL) ORDER BY 1'
                ),
                {"since": since},
            ).all()
        return [{"user_id": r.user_id, "email": r.email} for r in rows]

    async def local_usage(self, since: datetime) -> list[dict[str, Any]]:
        return await asyncio.to_thread(self._local_usage, since)

    def _local_usage(self, since: datetime) -> list[dict[str, Any]]:
        from sqlalchemy import text  # noqa: PLC0415

        with self._engine.connect() as conn:
            rows = conn.execute(
                text(
                    "SELECT u.worker_id, COALESCE(w.name, u.worker_id) AS worker_name, u.user_id::text AS user_id, "
                    "(array_agg(lower(u.email) ORDER BY u.at DESC))[1] AS email, count(*) AS requests, COALESCE(sum(u.input_tokens), 0) AS input_tokens, "
                    'COALESCE(sum(u.output_tokens), 0) AS output_tokens FROM "pleiades"."usage" u '
                    'LEFT JOIN "pleiades"."workers" w ON w.id = u.worker_id '
                    "WHERE u.local AND u.worker_id IS NOT NULL AND u.at >= :since "
                    "GROUP BY u.worker_id, w.name, u.user_id ORDER BY worker_name, email, user_id"
                ),
                {"since": since},
            ).all()
        return [
            {
                "worker_id": r.worker_id,
                "worker_name": r.worker_name,
                "user_id": r.user_id,
                "email": r.email,
                "requests": int(r.requests),
                "input_tokens": int(r.input_tokens),
                "output_tokens": int(r.output_tokens),
            }
            for r in rows
        ]

    # -- Auto --

    async def auto_choices(self, since: datetime) -> list[dict[str, Any]]:
        return await asyncio.to_thread(self._auto_choices, since)

    def _auto_choices(self, since: datetime) -> list[dict[str, Any]]:
        from sqlalchemy import text  # noqa: PLC0415

        with self._engine.connect() as conn:
            rows = conn.execute(
                text(
                    "SELECT tier, model, downgraded, count(*) AS n FROM \"pleiades\".\"auto_decisions\" "
                    "WHERE at >= :since GROUP BY tier, model, downgraded ORDER BY tier, model"
                ),
                {"since": since},
            ).all()
        return [{"tier": int(r.tier), "model": r.model, "downgraded": r.downgraded, "count": int(r.n)} for r in rows]

    # -- usage over time (Quotas page) --

    def _run(self, query: uq.Query) -> list[Any]:
        from sqlalchemy import text  # noqa: PLC0415

        with self._engine.connect() as conn:
            return list(conn.execute(text(query.sql), query.params).all())

    async def identities_page(
        self, f: uq.UsageFilter, now: Optional[datetime] = None
    ) -> tuple[list[dict[str, Any]], int]:
        """One page of users with the used weighted tokens of each window, and the total of matching users.

        One SQL statement. The label (e-mail, name) comes from ``identities``; a user with usage and no identity row has none.
        """
        now = now or datetime.now(timezone.utc)
        rows = await asyncio.to_thread(self._run, uq.build_list_query(f, now, self._zone))
        total = int(rows[0].total) if rows else 0
        users = []
        for r in rows:
            if r.user_id is None:
                continue
            override = (
                {"5h": number(r.limit_5h), "week": number(r.limit_week), "month": number(r.limit_month)}
                if r.has_override
                else None
            )
            users.append(
                {
                    "user_id": r.user_id,
                    "email": r.email,
                    "name": r.name,
                    "first_seen_at": iso(r.first_seen_at),
                    "last_seen_at": iso(r.last_seen_at),
                    "used": {"5h": float(r.used_5h), "week": float(r.used_week), "month": float(r.used_month)},
                    "override": override,
                }
            )
        return users, total

    async def usage_series(self, f: uq.UsageFilter, now: Optional[datetime] = None) -> list[dict[str, Any]]:
        """Usage of each local day of the range, zeros included."""
        now = now or datetime.now(timezone.utc)
        rows = await asyncio.to_thread(self._run, uq.build_series_query(f, now, self._zone))
        return uq.fill_series([r._asdict() for r in rows], uq.range_days(now, self._zone, f.days))

    async def usage_by_model(self, f: uq.UsageFilter, now: Optional[datetime] = None) -> list[dict[str, Any]]:
        now = now or datetime.now(timezone.utc)
        rows = await asyncio.to_thread(self._run, uq.build_by_model_query(f, now, self._zone))
        return [
            {
                "model": r.model,
                "requests": int(r.requests),
                "input_tokens": int(r.input_tokens),
                "output_tokens": int(r.output_tokens),
                "weighted_tokens": float(r.weighted_tokens),
            }
            for r in rows
        ]

    async def usage_top(
        self, f: uq.UsageFilter, limit: int = uq.DEFAULT_TOP, now: Optional[datetime] = None
    ) -> list[dict[str, Any]]:
        now = now or datetime.now(timezone.utc)
        rows = await asyncio.to_thread(self._run, uq.build_top_query(f, now, self._zone, limit))
        return [
            {
                "user_id": r.user_id,
                "email": r.email,
                "name": r.name,
                "requests": int(r.requests),
                "input_tokens": int(r.input_tokens),
                "output_tokens": int(r.output_tokens),
                "weighted_tokens": float(r.weighted_tokens),
            }
            for r in rows
        ]

    async def usage_summary(self, f: uq.UsageFilter, now: Optional[datetime] = None) -> dict[str, Any]:
        now = now or datetime.now(timezone.utc)
        (r,) = await asyncio.to_thread(self._run, uq.build_summary_query(f, now, self._zone))
        return {
            "requests": int(r.requests),
            "input_tokens": int(r.input_tokens),
            "output_tokens": int(r.output_tokens),
            "real_tokens": int(r.input_tokens) + int(r.output_tokens),
            "weighted_tokens": float(r.weighted_tokens),
            "active_users": int(r.active_users),
        }

    async def usage_export(self, f: uq.UsageFilter, now: Optional[datetime] = None) -> list[dict[str, Any]]:
        """Rows per user, day and model for the users of the filter, in the order of the list."""
        now = now or datetime.now(timezone.utc)
        rows = await asyncio.to_thread(self._run, uq.build_export_query(f, now, self._zone))
        return [r._asdict() for r in rows]

    # -- one user (User_Detail) --

    async def alias_groups(self) -> dict[str, list[dict[str, str]]]:
        """Per user id, the other identities with the same Alias_Key (possible duplicate accounts)."""
        from server.identity.aliasing import duplicate_groups  # noqa: PLC0415

        rows = await asyncio.to_thread(
            self._run,
            uq.Query("SELECT user_id::text AS user_id, email FROM \"pleiades\".\"identities\" WHERE email <> ''", {}),
        )
        return duplicate_groups((r.user_id, r.email) for r in rows)

    async def identity_detail(self, user_id: str) -> Optional[dict[str, Any]]:
        """The identity snapshot with the key metadata the Gateway last saw, or ``None`` when there is no record."""
        rows = await asyncio.to_thread(
            self._run,
            uq.Query(
                "SELECT user_id::text AS user_id, email, name, first_seen_at, last_seen_at, key_created_at, "
                "key_expires_at, key_last_used_at FROM \"pleiades\".\"identities\" WHERE user_id = CAST(:user_id AS uuid)",
                {"user_id": user_id},
            ),
        )
        if not rows:
            return None
        r = rows[0]
        return {
            "user_id": r.user_id,
            "email": r.email,
            "name": r.name,
            "first_seen_at": iso(r.first_seen_at),
            "last_seen_at": iso(r.last_seen_at),
            "key": {
                "exists": r.key_created_at is not None,
                "created_at": iso(r.key_created_at),
                "expires_at": iso(r.key_expires_at),
                "last_used_at": iso(r.key_last_used_at),
            },
        }

    async def in_flight(self, user_id: str, now: Optional[datetime] = None) -> dict[str, Any]:
        """Live ``held`` reservations of the user: how many and their estimated weighted tokens."""
        now = now or datetime.now(timezone.utc)
        rows = await asyncio.to_thread(
            self._run,
            uq.Query(
                "SELECT count(*) AS n, COALESCE(sum(estimated_weighted_tokens), 0) AS total "
                "FROM \"pleiades\".\"quota_reservations\" "
                "WHERE user_id = CAST(:user_id AS uuid) AND state = 'held' AND expires_at > :now",
                {"user_id": user_id, "now": now},
            ),
        )
        return {"count": int(rows[0].n), "weighted_tokens": float(rows[0].total)}


__all__: Sequence[str] = ["PanelReader", "PostgresPanelReader", "JOB_STATES"]
