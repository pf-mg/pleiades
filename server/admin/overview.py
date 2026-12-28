"""Pure functions behind the Cluster page (spec worker-model-push-and-panel, Requirements 13 and 14).

Nothing here reads a database, a clock or the network. Every function takes the data (and ``now``) as arguments and
returns plain values, so the same input gives the same output (Requirement 13.9). The SQL that feeds these functions
is in ``server.admin.overview_queries`` and the route is in ``server.admin.overview_routes``.

* Worker counts (13.2), the VRAM card and the VRAM per worker chart (13.3, 14.5).
* The job error rate (13.6).
* The Alerts (13.7 to 13.9, 14.12).
* The time bucket of a chart point (14.1, 14.3, 14.4).

A worker "serves jobs" when its state is ``online`` and it is not under a Timed_Pause (``paused_until`` in the
future). The state ``paused`` of a worker row means measuring or not ready yet, so such a worker is counted as online
in the first card (13.2) but offers no capacity in the VRAM card.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Any, Iterable, Mapping, Optional, Sequence

from server.governance.allocation import parse_hardware
from server.workers.pause import is_serving

# -- Chart_Range and time buckets (14.1, 14.3, 14.4) ---------------------------------------------------------------

CHART_RANGES: tuple[str, ...] = ("24h", "7d", "30d")
DEFAULT_RANGE = "24h"
RANGE_WINDOW: Mapping[str, timedelta] = {"24h": timedelta(hours=24), "7d": timedelta(days=7), "30d": timedelta(days=30)}
# 1 hour, 6 hours and 1 day. Buckets are aligned to the Unix epoch in UTC, as ``date_bin`` does in the SQL.
BUCKET_WIDTH: Mapping[str, timedelta] = {"24h": timedelta(hours=1), "7d": timedelta(hours=6), "30d": timedelta(days=1)}
EPOCH = datetime(1970, 1, 1, tzinfo=timezone.utc)

TOP_MODELS = 8
MAX_ALERTS = 10
OFFLINE_AFTER = timedelta(minutes=5)
OFFLINE_LOOKBACK = timedelta(hours=24)
QUEUED_AFTER = timedelta(minutes=5)
FAILURE_LOOKBACK = timedelta(hours=24)
CERT_WARNING_DAYS = 30
CERT_CRITICAL_DAYS = 7

CRITICAL, WARNING, INFO = "critical", "warning", "info"
SEVERITY_RANK: Mapping[str, int] = {CRITICAL: 0, WARNING: 1, INFO: 2}

ALERT_KINDS: tuple[str, ...] = (
    "worker_offline",
    "too_large",
    "operation_failed",
    "job_queued",
    "outdated_agent",
    "cert_expiry",
)
FIT_ALERT_STATUSES = frozenset({"too_large", "offloaded"})
FAILED_STATES = frozenset({"failed", "rolled_back"})


def _utc(value: datetime) -> datetime:
    return value.replace(tzinfo=timezone.utc) if value.tzinfo is None else value.astimezone(timezone.utc)


def parse_range(value: Any) -> str:
    """The Chart_Range named by ``value``; ``ValueError`` for anything else (Requirement 15.8)."""
    if isinstance(value, str) and value in CHART_RANGES:
        return value
    raise ValueError("The range must be one of 24h, 7d or 30d.")


def bucket_for(chart_range: str, timestamp: datetime) -> datetime:
    """The start of the bucket that holds ``timestamp``: the largest multiple of the bucket width not after it."""
    width = BUCKET_WIDTH[chart_range]
    offset = (_utc(timestamp) - EPOCH) // timedelta(microseconds=1)
    step = width // timedelta(microseconds=1)
    return EPOCH + timedelta(microseconds=offset - offset % step)


def window_start(chart_range: str, now: datetime) -> datetime:
    """The first instant of the chart: the start of the bucket that holds ``now`` minus the window."""
    return bucket_for(chart_range, _utc(now) - RANGE_WINDOW[chart_range])


def bucket_starts(chart_range: str, now: datetime) -> list[datetime]:
    """Every bucket of the chart, contiguous and increasing, from ``window_start`` to the bucket of ``now``."""
    width = BUCKET_WIDTH[chart_range]
    current, last = window_start(chart_range, now), bucket_for(chart_range, now)
    out = []
    while current <= last:
        out.append(current)
        current += width
    return out


# -- worker counts and VRAM (13.2, 13.3, 14.5) -------------------------------------------------------------------

def _paused_until(worker: Mapping[str, Any]) -> Optional[datetime]:
    value = worker.get("paused_until")
    return _utc(value) if isinstance(value, datetime) else None


def is_timed_pause(worker: Mapping[str, Any], now: datetime) -> bool:
    until = _paused_until(worker)
    return until is not None and until > _utc(now)


def serves_jobs(worker: Mapping[str, Any], now: datetime) -> bool:
    """State ``online`` and no Timed_Pause: the only workers that offer capacity."""
    return is_serving(worker.get("state"), worker.get("paused_until"), _utc(now))


@dataclass(frozen=True)
class WorkerCounts:
    online: int
    total: int
    timed_paused: int


def worker_counts(workers: Iterable[Mapping[str, Any]], now: datetime) -> WorkerCounts:
    """``online`` counts the states ``online`` and ``paused``; ``total`` excludes ``revoked`` workers."""
    online = total = timed_paused = 0
    for worker in workers:
        state = worker.get("state")
        if state == "revoked":
            continue
        total += 1
        online += state in ("online", "paused")
        timed_paused += is_timed_pause(worker, now)
    return WorkerCounts(online, total, timed_paused)


@dataclass(frozen=True)
class WorkerVram:
    worker_id: str
    name: str
    used_gb: float
    usable_gb: float


def vram_per_worker(workers: Iterable[Mapping[str, Any]], now: datetime, reserve_gb: float = 0.0) -> list[WorkerVram]:
    """One entry per worker that serves jobs, in name order. Used VRAM is total minus free of the latest heartbeat."""
    out = []
    for worker in workers:
        if not serves_jobs(worker, now):
            continue
        hardware = parse_hardware(str(worker.get("id") or ""), worker.get("hardware"))
        out.append(
            WorkerVram(
                hardware.worker_id,
                str(worker.get("name") or hardware.worker_id),
                hardware.total_gb - hardware.free_gb,
                hardware.usable_gb(reserve_gb),
            )
        )
    return sorted(out, key=lambda w: (w.name.lower(), w.worker_id))


@dataclass(frozen=True)
class VramCard:
    used_gb: float
    usable_gb: float
    percent: Optional[float]  # ``None`` when no capacity is offered


def vram_card(workers: Iterable[Mapping[str, Any]], now: datetime, reserve_gb: float = 0.0) -> VramCard:
    entries = vram_per_worker(workers, now, reserve_gb)
    used = sum(w.used_gb for w in entries)
    usable = sum(w.usable_gb for w in entries)
    return VramCard(used, usable, (min(100.0, used / usable * 100.0) if usable > 0 else None))


# -- error rate (13.6) -------------------------------------------------------------------------------------------

def error_rate(done: int, failed: int, max_retries_exceeded: int) -> Optional[float]:
    """``(failed + max_retries_exceeded) / (done + failed + max_retries_exceeded)``, or ``None`` when no job ended."""
    ended = done + failed + max_retries_exceeded
    return None if ended <= 0 else (failed + max_retries_exceeded) / ended


# -- Alerts (13.7 to 13.9, 14.12) --------------------------------------------------------------------------------

@dataclass(frozen=True)
class Alert:
    kind: str
    severity: str
    at: datetime
    worker_id: Optional[str] = None
    worker_name: Optional[str] = None
    model: Optional[str] = None
    # Facts the Panel shows in the localized title: ``fit_status``, ``source``, ``code``, ``count``, ``days_left``...
    detail: Mapping[str, Any] = field(default_factory=dict)

    def as_json(self) -> dict[str, Any]:
        return {
            "kind": self.kind,
            "severity": self.severity,
            "at": _utc(self.at).isoformat(),
            "worker_id": self.worker_id,
            "worker_name": self.worker_name,
            "model": self.model,
            "detail": dict(self.detail),
        }


@dataclass(frozen=True)
class WorkerFact:
    id: str
    name: str
    state: str
    last_heartbeat_at: Optional[datetime]
    update_state: str = "current"


@dataclass(frozen=True)
class FitFact:
    """A model announced by a worker that is allocated to it, with its Fit_Status."""

    worker_id: str
    worker_name: str
    model: str
    fit_status: str
    at: Optional[datetime]


@dataclass(frozen=True)
class FailureFact:
    """A finished Model_Operation (``source="operation"``) or update attempt (``source="update"``)."""

    source: str
    worker_id: str
    worker_name: str
    state: str
    at: datetime
    model: Optional[str] = None
    result_code: Optional[str] = None


@dataclass(frozen=True)
class QueuedFact:
    """The jobs queued for one model: how many, and when the oldest one was created."""

    model: str
    count: int
    oldest_created_at: datetime


@dataclass(frozen=True)
class AlertSnapshot:
    now: datetime
    workers: Sequence[WorkerFact] = ()
    fits: Sequence[FitFact] = ()
    failures: Sequence[FailureFact] = ()
    queued: Sequence[QueuedFact] = ()
    certificate_days_left: Optional[int] = None


def _sort_key(alert: Alert) -> tuple[Any, ...]:
    # Severity first, then the newest, then a fixed tie-break so the order never depends on the input order.
    return (
        SEVERITY_RANK[alert.severity],
        -((_utc(alert.at) - EPOCH) // timedelta(microseconds=1)),
        alert.kind,
        alert.worker_id or "",
        alert.model or "",
    )


def all_alerts(snapshot: AlertSnapshot) -> list[Alert]:
    """Every Alert of the six kinds, sorted by severity, then newest first."""
    now = _utc(snapshot.now)
    alerts: list[Alert] = []
    for w in snapshot.workers:
        beat = _utc(w.last_heartbeat_at) if w.last_heartbeat_at is not None else None
        if w.state == "offline" and beat is not None and OFFLINE_AFTER < now - beat <= OFFLINE_LOOKBACK:
            alerts.append(Alert("worker_offline", WARNING, beat, w.id, w.name))
        if w.state != "revoked" and w.update_state == "outdated":
            alerts.append(Alert("outdated_agent", INFO, beat or now, w.id, w.name))
    for f in snapshot.fits:
        if f.fit_status in FIT_ALERT_STATUSES:
            alerts.append(
                Alert("too_large", WARNING, _utc(f.at) if f.at else now, f.worker_id, f.worker_name, f.model, {"fit_status": f.fit_status})
            )
    for x in snapshot.failures:
        if x.state in FAILED_STATES and now - FAILURE_LOOKBACK <= _utc(x.at):
            alerts.append(
                Alert(
                    "operation_failed",
                    WARNING,
                    _utc(x.at),
                    x.worker_id,
                    x.worker_name,
                    x.model,
                    {"source": x.source, "state": x.state, "code": x.result_code},
                )
            )
    for q in snapshot.queued:
        waited = now - _utc(q.oldest_created_at)
        if q.count > 0 and waited > QUEUED_AFTER:
            alerts.append(
                Alert("job_queued", WARNING, _utc(q.oldest_created_at), None, None, q.model, {"count": q.count, "wait_seconds": int(waited.total_seconds())})
            )
    days = snapshot.certificate_days_left
    if days is not None and days <= CERT_WARNING_DAYS:
        severity = CRITICAL if days <= CERT_CRITICAL_DAYS else WARNING
        alerts.append(Alert("cert_expiry", severity, now, detail={"days_left": days}))
    return sorted(alerts, key=_sort_key)


def derive_alerts(snapshot: AlertSnapshot, limit: int = MAX_ALERTS) -> list[Alert]:
    """At most ``limit`` Alerts, the most severe and newest first. Pure: the same snapshot gives the same list."""
    return all_alerts(snapshot)[: max(0, limit)]
