"""Pleiades metrics in the Prometheus text format.

``GET /metrics`` is an administrator route on the admin listener (port 4443) only. It is an independent
implementation: the upstream Prometheus integration is a premium feature and is not used. No Prometheus or
Grafana is deployed; an operator who runs one scrapes this route with an administrator key.

Job and worker figures are read from PostgreSQL at scrape time, so they are correct after a restart and
the same on every process:

* ``pleiades_queue_jobs{model}``: jobs waiting in the queue.
* ``pleiades_workers{state}``: workers by state (every state is listed, with 0 when empty).
* ``pleiades_job_wait_seconds{model}``: histogram of the time from enqueue to the first start.
* ``pleiades_job_run_seconds{model}``: histogram of the time from start to the end of finished jobs.
* ``pleiades_job_errors_total{code}``: jobs that ended with an error, by error code.
* ``pleiades_http_errors_total{code}``: error responses sent by this process, by Pleiades error code.

The module does not import the gateway at module level, so it can be tested alone.
"""

from __future__ import annotations

import asyncio
import logging
import os
import threading
from collections import Counter
from dataclasses import dataclass, field
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Any, Callable, Mapping, Optional, Protocol, Sequence

from fastapi import APIRouter, Depends
from fastapi.responses import PlainTextResponse

from server import tls

logger = logging.getLogger(__name__)

ROUTE = "/metrics"
HEALTH_ROUTE = "/pleiades/admin/health"
CONTENT_TYPE = "text/plain; version=0.0.4; charset=utf-8"
WORKER_STATES: tuple[str, ...] = ("online", "offline", "paused", "revoked")
BUCKETS: tuple[float, ...] = (0.1, 0.5, 1, 2.5, 5, 10, 30, 60, 120, 300, 600)

# -- error counters of this process --

_lock = threading.Lock()
_http_errors: Counter[str] = Counter()


def record_error(code: str) -> None:
    """Count one error response by its Pleiades error code."""
    with _lock:
        _http_errors[code] += 1


def http_error_counts() -> dict[str, int]:
    with _lock:
        return dict(_http_errors)


def reset_errors() -> None:
    with _lock:
        _http_errors.clear()


# -- snapshot --


@dataclass
class Histogram:
    """Cumulative bucket counts for one label set, in the order of ``BUCKETS``."""

    buckets: list[int]
    count: int
    total: float


@dataclass
class Snapshot:
    queue: dict[str, int] = field(default_factory=dict)
    workers: dict[str, int] = field(default_factory=dict)
    wait: dict[str, Histogram] = field(default_factory=dict)
    run: dict[str, Histogram] = field(default_factory=dict)
    job_errors: dict[str, int] = field(default_factory=dict)
    http_errors: dict[str, int] = field(default_factory=dict)


class MetricsSource(Protocol):
    async def snapshot(self) -> Snapshot: ...


def _bucket_columns(expression: str) -> str:
    # The bounds are constants of this module, never user input.
    return ", ".join(f"count(*) FILTER (WHERE {expression} <= {float(b)!r})" for b in BUCKETS)


class PostgresMetricsSource:
    """Reads the job and worker figures from the ``pleiades`` schema."""

    def __init__(self, database_url: str) -> None:
        from sqlalchemy import create_engine  # noqa: PLC0415

        from server.database import sqlalchemy_url  # noqa: PLC0415

        self._engine = create_engine(sqlalchemy_url(database_url), pool_pre_ping=True, pool_size=1, max_overflow=2)

    def dispose(self) -> None:
        self._engine.dispose()

    async def snapshot(self) -> Snapshot:
        snap = await asyncio.to_thread(self._read)
        snap.http_errors = http_error_counts()
        return snap

    def _histograms(self, conn: Any, expression: str, where: str) -> dict[str, Histogram]:
        from sqlalchemy import text  # noqa: PLC0415

        rows = conn.execute(
            text(
                f"SELECT model, count(*), COALESCE(sum({expression}), 0), {_bucket_columns(expression)} "
                f'FROM "pleiades"."jobs" WHERE {where} GROUP BY model'
            )
        )
        return {r[0]: Histogram([int(v) for v in r[3:]], int(r[1]), float(r[2])) for r in rows}

    def _read(self) -> Snapshot:
        from sqlalchemy import text  # noqa: PLC0415

        wait = "EXTRACT(EPOCH FROM (started_at - created_at))"
        run = "EXTRACT(EPOCH FROM (finished_at - started_at))"
        snap = Snapshot()
        with self._engine.connect() as conn:
            snap.queue = {
                r[0]: int(r[1])
                for r in conn.execute(
                    text("SELECT model, count(*) FROM \"pleiades\".\"jobs\" WHERE state = 'queued' GROUP BY model")
                )
            }
            snap.workers = {r[0]: int(r[1]) for r in conn.execute(text('SELECT state, count(*) FROM "pleiades"."workers" GROUP BY state'))}
            snap.wait = self._histograms(conn, wait, "started_at IS NOT NULL")
            snap.run = self._histograms(conn, run, "state = 'done' AND started_at IS NOT NULL AND finished_at IS NOT NULL")
            snap.job_errors = {
                r[0]: int(r[1])
                for r in conn.execute(
                    text('SELECT error_code, count(*) FROM "pleiades"."jobs" WHERE error_code IS NOT NULL GROUP BY error_code')
                )
            }
        return snap


# -- rendering --


def escape_label(value: str) -> str:
    return value.replace("\\", "\\\\").replace("\n", "\\n").replace('"', '\\"')


def _labels(**labels: str) -> str:
    return "{" + ",".join(f'{k}="{escape_label(str(v))}"' for k, v in labels.items()) + "}"


def _number(value: float) -> str:
    return repr(int(value)) if float(value).is_integer() else repr(float(value))


def _histogram(lines: list[str], name: str, help_: str, data: Mapping[str, Histogram]) -> None:
    lines += [f"# HELP {name} {help_}", f"# TYPE {name} histogram"]
    for model in sorted(data):
        h = data[model]
        for bound, count in zip(BUCKETS, h.buckets):
            lines.append(f"{name}_bucket{_labels(model=model, le=_number(bound))} {count}")
        lines.append(f"{name}_bucket{_labels(model=model, le='+Inf')} {h.count}")
        lines.append(f"{name}_sum{_labels(model=model)} {_number(h.total)}")
        lines.append(f"{name}_count{_labels(model=model)} {h.count}")


def _series(lines: list[str], name: str, kind: str, help_: str, label: str, data: Mapping[str, int]) -> None:
    lines += [f"# HELP {name} {help_}", f"# TYPE {name} {kind}"]
    lines += [f"{name}{_labels(**{label: key})} {data[key]}" for key in sorted(data)]


def render(snap: Snapshot) -> str:
    """Prometheus text exposition of a snapshot."""
    workers = {state: 0 for state in WORKER_STATES} | snap.workers
    lines: list[str] = []
    _series(lines, "pleiades_queue_jobs", "gauge", "Jobs waiting in the queue, by model.", "model", snap.queue)
    _series(lines, "pleiades_workers", "gauge", "Workers by state.", "state", workers)
    _histogram(lines, "pleiades_job_wait_seconds", "Time from enqueue to the first start of a job.", snap.wait)
    _histogram(lines, "pleiades_job_run_seconds", "Time from start to the end of a finished job.", snap.run)
    _series(lines, "pleiades_job_errors_total", "counter", "Jobs that ended with an error, by error code.", "code", snap.job_errors)
    _series(lines, "pleiades_http_errors_total", "counter", "Error responses sent by this process, by error code.", "code", snap.http_errors)
    return "\n".join(lines) + "\n"


def default_certificate_path() -> Path:
    return Path(os.environ.get("PLEIADES_TLS_DIR", "/etc/rocket-platform/tls")) / "server.crt"


class CertificateHealth:
    """Server_Certificate expiry for the health payload, with one warning log line per calendar day (13.1, 13.2)."""

    def __init__(self, path: Path | None = None, clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc)) -> None:
        self._path = path if path is not None else default_certificate_path()
        self._clock = clock
        self._last_logged: date | None = None

    def report(self) -> dict[str, Any] | None:
        """``{"expires_at", "days_left", "warn"}``, or ``None`` when there is no readable certificate."""
        now = self._clock()
        try:
            status = tls.certificate_status(self._path, now)
        except (OSError, ValueError):
            return None
        if tls.should_log_expiry_warning(self._last_logged, now, status):
            self._last_logged = now.date()
            logger.warning(
                "Server certificate expires in %d days (%s); renew it with platform-ca.py renew",
                status.days_left,
                status.expires_at.isoformat(),
            )
        return {"expires_at": status.expires_at.isoformat(), "days_left": status.days_left, "warn": status.warn}


def health_payload(certificate: CertificateHealth) -> dict[str, Any]:
    return {"certificate": certificate.report()}


def build_router(
    source: MetricsSource,
    *,
    admin_dependency: Optional[Callable[..., Any]] = None,
    certificate: CertificateHealth | None = None,
) -> APIRouter:
    """``GET /metrics`` and ``GET /pleiades/admin/health`` for gateway administrators."""
    if admin_dependency is None:
        from server.auth.ip_allowlist import _default_admin_dependency  # noqa: PLC0415

        admin_dependency = _default_admin_dependency()
    certificate = certificate if certificate is not None else CertificateHealth()
    router = APIRouter(tags=["pleiades"])

    @router.get(ROUTE, include_in_schema=False)
    async def metrics(actor: str = Depends(admin_dependency)) -> PlainTextResponse:
        certificate.report()
        return PlainTextResponse(render(await source.snapshot()), media_type=CONTENT_TYPE)

    @router.get(HEALTH_ROUTE, include_in_schema=False)
    async def health(actor: str = Depends(admin_dependency)) -> dict[str, Any]:
        return health_payload(certificate)

    return router


__all__: Sequence[str] = [
    "CertificateHealth",
    "health_payload",
    "PostgresMetricsSource",
    "Snapshot",
    "build_router",
    "http_error_counts",
    "record_error",
    "render",
]
