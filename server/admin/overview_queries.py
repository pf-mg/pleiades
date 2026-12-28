"""SQL of the Cluster page (spec worker-model-push-and-panel, Requirements 14 and 15.3).

One statement per metric, each one aggregating in the database: the charts group ``usage`` and ``jobs`` by time bucket
or by model, and no statement selects the ``payload`` column of a job or returns a raw row. The Cluster page never
causes a query per worker or per job.

``OverviewQueries`` is a mixin of ``PostgresPanelReader``: it needs only ``self._engine`` (a SQLAlchemy engine). Times
are ``datetime`` objects in UTC and numbers are ``float`` or ``int``, ready for JSON.

The bucket queries have no ``ORDER BY``: with it PostgreSQL estimates one group per row and sorts a million rows\nto disk (about 0.8 s for 1 million rows in 30 days); without it, it hashes the 31 groups (about 0.35 s). The rows are\nsorted here.\n\nTime buckets use ``date_bin`` with the Unix epoch as origin, so the bucket of a row is the one that
``server.admin.overview.bucket_for`` gives for the same instant.
"""

from __future__ import annotations

import asyncio
from datetime import datetime
from typing import Any, Optional, Protocol

from server.admin import overview as ov

MAX_FACTS = 50

_BIN_ORIGIN = "TIMESTAMPTZ '1970-01-01 00:00:00+00'"


def _bin(column: str) -> str:
    return f"date_bin(make_interval(secs => CAST(:width AS double precision)), {column}, {_BIN_ORIGIN})"


def _number(value: Any) -> Optional[float]:
    return None if value is None else float(value)


class OverviewReader(Protocol):
    async def overview_workers(self) -> list[dict[str, Any]]: ...

    async def overview_job_states(self) -> dict[str, int]: ...

    async def overview_job_outcomes(self, since: datetime) -> dict[str, int]: ...

    async def overview_fits(self) -> list[dict[str, Any]]: ...

    async def overview_failures(self, since: datetime) -> list[dict[str, Any]]: ...

    async def overview_queued(self, older_than: datetime) -> list[dict[str, Any]]: ...

    async def chart_requests(self, chart_range: str, now: datetime) -> list[dict[str, Any]]: ...

    async def chart_job_time(self, chart_range: str, now: datetime) -> list[dict[str, Any]]: ...

    async def chart_jobs_by_model(self, chart_range: str, now: datetime) -> dict[str, Any]: ...


class OverviewQueries:
    """Mixin with the Overview_Data queries. Each public method runs its one statement in a worker thread."""

    _engine: Any

    def _rows(self, sql: str, params: Optional[dict[str, Any]] = None) -> list[Any]:
        from sqlalchemy import text  # noqa: PLC0415

        with self._engine.connect() as conn:
            return list(conn.execute(text(sql), params or {}).all())

    # -- cards and alerts --

    async def overview_workers(self) -> list[dict[str, Any]]:
        """Every worker that is not revoked: state, latest heartbeat, hardware, Timed_Pause deadline, update state."""
        return await asyncio.to_thread(self._overview_workers)

    def _overview_workers(self) -> list[dict[str, Any]]:
        rows = self._rows(
            'SELECT id, name, state, last_heartbeat_at, hardware, paused_until, update_state FROM "pleiades"."workers" '
            "WHERE state <> 'revoked' ORDER BY lower(name), id"
        )
        return [
            {
                "id": r.id,
                "name": r.name,
                "state": r.state,
                "last_heartbeat_at": r.last_heartbeat_at,
                "hardware": r.hardware or {},
                "paused_until": r.paused_until,
                "update_state": r.update_state,
            }
            for r in rows
        ]

    async def overview_job_states(self) -> dict[str, int]:
        """``{"running": n, "queued": n}``: leased and running jobs, and queued jobs."""
        return await asyncio.to_thread(self._overview_job_states)

    def _overview_job_states(self) -> dict[str, int]:
        rows = self._rows(
            'SELECT state, count(*) AS n FROM "pleiades"."jobs" '
            "WHERE state IN ('leased', 'running', 'queued') GROUP BY state"
        )
        by_state = {r.state: int(r.n) for r in rows}
        return {"running": by_state.get("leased", 0) + by_state.get("running", 0), "queued": by_state.get("queued", 0)}

    async def overview_job_outcomes(self, since: datetime) -> dict[str, int]:
        """Jobs finished since ``since`` in each ending state: ``done``, ``failed``, ``max_retries_exceeded``."""
        return await asyncio.to_thread(self._overview_job_outcomes, since)

    def _overview_job_outcomes(self, since: datetime) -> dict[str, int]:
        rows = self._rows(
            'SELECT state, count(*) AS n FROM "pleiades"."jobs" '
            "WHERE finished_at >= :since AND state IN ('done', 'failed', 'max_retries_exceeded') GROUP BY state",
            {"since": since},
        )
        by_state = {r.state: int(r.n) for r in rows}
        return {s: by_state.get(s, 0) for s in ("done", "failed", "max_retries_exceeded")}

    async def overview_fits(self) -> list[dict[str, Any]]:
        """Models allocated to a worker whose Fit_Status is ``too_large`` or ``offloaded`` (newest check first)."""
        return await asyncio.to_thread(self._overview_fits)

    def _overview_fits(self) -> list[dict[str, Any]]:
        rows = self._rows(
            "SELECT m.worker_id, w.name AS worker_name, m.model, m.fit_status, m.fit_checked_at "
            'FROM "pleiades"."worker_models" m '
            'JOIN "pleiades"."worker_allocations" a ON a.worker_id = m.worker_id AND a.model = m.model '
            "AND a.state = 'active' "
            'JOIN "pleiades"."workers" w ON w.id = m.worker_id AND w.state <> \'revoked\' '
            "WHERE m.fit_status IN ('too_large', 'offloaded') "
            f"ORDER BY m.fit_checked_at DESC NULLS LAST, m.worker_id, m.model LIMIT {MAX_FACTS}"
        )
        return [
            {
                "worker_id": r.worker_id,
                "worker_name": r.worker_name,
                "model": r.model,
                "fit_status": r.fit_status,
                "at": r.fit_checked_at,
            }
            for r in rows
        ]

    async def overview_failures(self, since: datetime) -> list[dict[str, Any]]:
        """Failed Model_Operations and failed or rolled back update attempts since ``since`` (newest first)."""
        return await asyncio.to_thread(self._overview_failures, since)

    def _overview_failures(self, since: datetime) -> list[dict[str, Any]]:
        rows = self._rows(
            "SELECT source, worker_id, worker_name, model, state, result_code, at FROM ("
            "SELECT 'operation' AS source, o.worker_id, w.name AS worker_name, o.model, o.state, o.result_code, "
            'COALESCE(o.finished_at, o.started_at) AS at FROM "pleiades"."model_operations" o '
            'JOIN "pleiades"."workers" w ON w.id = o.worker_id AND w.state <> \'revoked\' '
            "WHERE o.state = 'failed' AND COALESCE(o.finished_at, o.started_at) >= :since "
            "UNION ALL "
            "SELECT 'update', u.worker_id, w.name, NULL, u.state, u.result_code, "
            'COALESCE(u.finished_at, u.started_at) FROM "pleiades"."update_attempts" u '
            'JOIN "pleiades"."workers" w ON w.id = u.worker_id AND w.state <> \'revoked\' '
            "WHERE u.state IN ('failed', 'rolled_back') AND COALESCE(u.finished_at, u.started_at) >= :since"
            f") f ORDER BY at DESC, worker_id LIMIT {MAX_FACTS}",
            {"since": since},
        )
        return [
            {
                "source": r.source,
                "worker_id": r.worker_id,
                "worker_name": r.worker_name,
                "model": r.model,
                "state": r.state,
                "result_code": r.result_code,
                "at": r.at,
            }
            for r in rows
        ]

    async def overview_queued(self, older_than: datetime) -> list[dict[str, Any]]:
        """Per model, the count of queued jobs and the age of the oldest, for models whose oldest job is older."""
        return await asyncio.to_thread(self._overview_queued, older_than)

    def _overview_queued(self, older_than: datetime) -> list[dict[str, Any]]:
        rows = self._rows(
            'SELECT model, count(*) AS n, min(created_at) AS oldest FROM "pleiades"."jobs" '
            "WHERE state = 'queued' GROUP BY model HAVING min(created_at) < :older_than "
            f"ORDER BY oldest, model LIMIT {MAX_FACTS}",
            {"older_than": older_than},
        )
        return [{"model": r.model, "count": int(r.n), "oldest_created_at": r.oldest} for r in rows]

    # -- charts --

    def _window(self, chart_range: str, now: datetime) -> dict[str, Any]:
        return {
            "start": ov.window_start(chart_range, now),
            "width": ov.BUCKET_WIDTH[chart_range].total_seconds(),
        }

    async def chart_requests(self, chart_range: str, now: datetime) -> list[dict[str, Any]]:
        """Per bucket: requests served by workers and by upstream providers, real and weighted tokens."""
        return await asyncio.to_thread(self._chart_requests, chart_range, now)

    def _chart_requests(self, chart_range: str, now: datetime) -> list[dict[str, Any]]:
        rows = self._rows(
            f"SELECT {_bin('at')} AS bucket, count(*) FILTER (WHERE local) AS local_n, "
            "count(*) FILTER (WHERE NOT local) AS upstream_n, "
            "COALESCE(sum(input_tokens + output_tokens), 0) AS real_tokens, "
            'COALESCE(sum(weighted_tokens), 0) AS weighted_tokens FROM "pleiades"."usage" '
            "WHERE at >= :start GROUP BY bucket",
            self._window(chart_range, now),
        )
        return [
            {
                "bucket": r.bucket,
                "local": int(r.local_n),
                "upstream": int(r.upstream_n),
                "real_tokens": int(r.real_tokens),
                "weighted_tokens": float(r.weighted_tokens),
            }
            for r in sorted(rows, key=lambda r: r.bucket)
        ]

    async def chart_job_time(self, chart_range: str, now: datetime) -> list[dict[str, Any]]:
        """Per bucket of ``finished_at``, for jobs in state ``done``: p50 and p95 duration, p95 queue wait, seconds."""
        return await asyncio.to_thread(self._chart_job_time, chart_range, now)

    def _chart_job_time(self, chart_range: str, now: datetime) -> list[dict[str, Any]]:
        duration = "extract(epoch FROM finished_at - started_at)"
        wait = "extract(epoch FROM started_at - created_at)"
        rows = self._rows(
            f"SELECT {_bin('finished_at')} AS bucket, count(*) AS n, "
            f"percentile_cont(0.5) WITHIN GROUP (ORDER BY {duration}) AS p50, "
            f"percentile_cont(0.95) WITHIN GROUP (ORDER BY {duration}) AS p95, "
            f"percentile_cont(0.95) WITHIN GROUP (ORDER BY {wait}) AS wait_p95 "
            'FROM "pleiades"."jobs" WHERE state = \'done\' AND finished_at >= :start AND started_at IS NOT NULL '
            "GROUP BY bucket",
            self._window(chart_range, now),
        )
        return [
            {
                "bucket": r.bucket,
                "jobs": int(r.n),
                "p50_seconds": _number(r.p50),
                "p95_seconds": _number(r.p95),
                "queue_p95_seconds": _number(r.wait_p95),
            }
            for r in sorted(rows, key=lambda r: r.bucket)
        ]

    async def chart_jobs_by_model(self, chart_range: str, now: datetime) -> dict[str, Any]:
        """The eight models with the most jobs created in the range, and the count of all the others."""
        return await asyncio.to_thread(self._chart_jobs_by_model, chart_range, now)

    def _chart_jobs_by_model(self, chart_range: str, now: datetime) -> dict[str, Any]:
        rows = self._rows(
            'WITH g AS (SELECT model, count(*) AS n FROM "pleiades"."jobs" WHERE created_at >= :start GROUP BY model) '
            "SELECT model, n, sum(n) OVER () AS total FROM g ORDER BY n DESC, model "
            f"LIMIT {ov.TOP_MODELS}",
            {"start": ov.window_start(chart_range, now)},
        )
        total = int(rows[0].total) if rows else 0
        models = [{"model": r.model, "count": int(r.n)} for r in rows]
        return {"models": models, "others": total - sum(m["count"] for m in models), "total": total}
