"""``GET /pleiades/admin/overview``: the Overview_Data of the Cluster page (spec worker-model-push-and-panel, Req. 15).

One admin-only route. It answers the five cards, the four chart series and the Alerts for a Chart_Range (``24h``,
``7d`` or ``30d``; default ``24h``; anything else is a 400 ``invalid_request``).

* The answer of each range is cached for 30 seconds, and a computation that is running is shared: any number of open
  Panels causes at most one computation per range per 30 seconds (Requirement 15.4).
* Each section reads the database on its own. When one read fails, the other sections are still answered and the
  failed one is marked ``{"available": false}`` (Requirement 15.9). A section never carries a raw row.
* The route is not in the worker or client route lists, so only the admin listener serves it, and only to a gateway
  administrator (Requirement 15.2).

The module does not import the gateway, so it can be tested alone.
"""

from __future__ import annotations

import asyncio
import logging
import time
from datetime import datetime, timedelta, timezone
from typing import Any, Awaitable, Callable, Optional

from fastapi import APIRouter, Depends, HTTPException, Query

from server.admin import overview as ov
from server.admin.overview_queries import OverviewReader

logger = logging.getLogger(__name__)

ROUTE = "/pleiades/admin/overview"
CACHE_SECONDS = 30.0
FAILED_CACHE_SECONDS = 5.0
ERROR_WINDOW = timedelta(hours=24)

DaysLeft = Callable[[datetime], Optional[int]]
UNAVAILABLE: dict[str, Any] = {"available": False}


def certificate_days_left(now: datetime) -> Optional[int]:
    """Days until the Gateway certificate expires, or ``None`` when there is no readable certificate.

    The existing ``/pleiades/admin/health`` route owns the daily log line, so this reads the file without logging.
    """
    from server import tls  # noqa: PLC0415
    from server.observability.metrics import default_certificate_path  # noqa: PLC0415

    try:
        return tls.certificate_status(default_certificate_path(), now).days_left
    except (OSError, ValueError):
        return None


class OverviewService:
    """Computes and caches the Overview_Data. ``clock`` is monotonic seconds, ``wall`` the current UTC time."""

    def __init__(
        self,
        reader: OverviewReader,
        *,
        days_left: DaysLeft = certificate_days_left,
        reserve_gb: float = 0.0,
        ttl: float = CACHE_SECONDS,
        clock: Callable[[], float] = time.monotonic,
        wall: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
    ) -> None:
        self._reader = reader
        self._days_left = days_left
        self._reserve_gb = reserve_gb
        self._ttl = ttl
        self._clock = clock
        self._wall = wall
        self._cache: dict[str, tuple[float, dict[str, Any]]] = {}
        self._inflight: dict[str, asyncio.Future[dict[str, Any]]] = {}

    async def get(self, chart_range: str) -> dict[str, Any]:
        cached = self._cache.get(chart_range)
        if cached is not None and cached[0] > self._clock():
            return cached[1]
        pending = self._inflight.get(chart_range)
        if pending is None:
            pending = asyncio.ensure_future(self._compute_and_store(chart_range))
            self._inflight[chart_range] = pending
            pending.add_done_callback(lambda _f, r=chart_range: self._inflight.pop(r, None))
        return await asyncio.shield(pending)

    async def _compute_and_store(self, chart_range: str) -> dict[str, Any]:
        payload = await self.compute(chart_range)
        # An answer with a failed section is kept for a short time only, so the retry button of the Panel soon
        # reads the database again, while a database that is down is not hit by every Panel at once.
        failed = any(
            section.get("available") is False
            for group in (payload["cards"], payload["charts"])
            for section in group.values()
        )
        self._cache[chart_range] = (self._clock() + (min(self._ttl, FAILED_CACHE_SECONDS) if failed else self._ttl), payload)
        return payload

    async def _section(self, name: str, call: Awaitable[Any]) -> Any:
        """The result of one read, or ``None`` when it failed. The cause is logged, never returned."""
        try:
            return await call
        except Exception as exc:  # noqa: BLE001 - a failed read marks its sections unavailable
            logger.warning("overview section %s failed: %s", name, type(exc).__name__)
            return None

    async def compute(self, chart_range: str) -> dict[str, Any]:
        now = self._wall()
        r = self._reader
        (workers, states, outcomes, fits, failures, queued, requests, job_time, by_model) = await asyncio.gather(
            self._section("workers", r.overview_workers()),
            self._section("job_states", r.overview_job_states()),
            self._section("job_outcomes", r.overview_job_outcomes(now - ERROR_WINDOW)),
            self._section("fits", r.overview_fits()),
            self._section("failures", r.overview_failures(now - ov.FAILURE_LOOKBACK)),
            self._section("queued", r.overview_queued(now - ov.QUEUED_AFTER)),
            self._section("requests", r.chart_requests(chart_range, now)),
            self._section("job_time", r.chart_job_time(chart_range, now)),
            self._section("jobs_by_model", r.chart_jobs_by_model(chart_range, now)),
        )
        return {
            "range": chart_range,
            "generated_at": now.isoformat(),
            "bucket_seconds": int(ov.BUCKET_WIDTH[chart_range].total_seconds()),
            "cards": self._cards(now, workers, states, outcomes),
            "charts": {
                "requests_tokens": self._requests_chart(chart_range, now, requests),
                "job_time": self._job_time_chart(chart_range, now, job_time),
                "vram_per_worker": self._vram_chart(now, workers),
                "jobs_by_model": UNAVAILABLE if by_model is None else {"available": True, **by_model},
            },
            "alerts": [a.as_json() for a in self._alerts(now, workers, fits, failures, queued)],
        }

    # -- cards --

    def _cards(self, now: datetime, workers: Any, states: Any, outcomes: Any) -> dict[str, Any]:
        cards: dict[str, Any] = {}
        if workers is None:
            cards["workers"] = cards["vram"] = cards["outdated"] = UNAVAILABLE
        else:
            counts = ov.worker_counts(workers, now)
            cards["workers"] = {
                "available": True,
                "online": counts.online,
                "total": counts.total,
                "offline": counts.total - counts.online,
                "timed_paused": counts.timed_paused,
            }
            vram = ov.vram_card(workers, now, self._reserve_gb)
            cards["vram"] = {"available": True, "used_gb": vram.used_gb, "usable_gb": vram.usable_gb, "percent": vram.percent}
            cards["outdated"] = {"available": True, "count": sum(1 for w in workers if w["update_state"] == "outdated")}
        cards["jobs"] = UNAVAILABLE if states is None else {"available": True, **states}
        if outcomes is None:
            cards["error_rate"] = UNAVAILABLE
        else:
            done, failed, exceeded = outcomes["done"], outcomes["failed"], outcomes["max_retries_exceeded"]
            cards["error_rate"] = {
                "available": True,
                "done": done,
                "failed": failed + exceeded,
                "rate": ov.error_rate(done, failed, exceeded),
            }
        return {key: cards[key] for key in ("workers", "vram", "jobs", "outdated", "error_rate")}

    # -- charts --

    def _requests_chart(self, chart_range: str, now: datetime, rows: Any) -> dict[str, Any]:
        if rows is None:
            return UNAVAILABLE
        by_bucket = {ov.bucket_for(chart_range, row["bucket"]): row for row in rows}
        empty = {"local": 0, "upstream": 0, "real_tokens": 0, "weighted_tokens": 0.0}
        points = []
        for start in ov.bucket_starts(chart_range, now):
            row = by_bucket.get(start, empty)
            points.append(
                {
                    "t": start.isoformat(),
                    "local": row["local"],
                    "upstream": row["upstream"],
                    "real_tokens": row["real_tokens"],
                    "weighted_tokens": row["weighted_tokens"],
                }
            )
        totals = {k: sum(p[k] for p in points) for k in ("local", "upstream", "real_tokens", "weighted_tokens")}
        totals["requests"] = totals["local"] + totals["upstream"]
        return {"available": True, "points": points, "totals": totals}

    def _job_time_chart(self, chart_range: str, now: datetime, rows: Any) -> dict[str, Any]:
        if rows is None:
            return UNAVAILABLE
        by_bucket = {ov.bucket_for(chart_range, row["bucket"]): row for row in rows}
        points = []
        for start in ov.bucket_starts(chart_range, now):
            row = by_bucket.get(start)
            points.append(
                {
                    "t": start.isoformat(),
                    "jobs": row["jobs"] if row else 0,
                    "p50_seconds": row["p50_seconds"] if row else None,
                    "p95_seconds": row["p95_seconds"] if row else None,
                    "queue_p95_seconds": row["queue_p95_seconds"] if row else None,
                }
            )
        return {"available": True, "points": points, "total_jobs": sum(p["jobs"] for p in points)}

    def _vram_chart(self, now: datetime, workers: Any) -> dict[str, Any]:
        if workers is None:
            return UNAVAILABLE
        entries = ov.vram_per_worker(workers, now, self._reserve_gb)
        return {
            "available": True,
            "workers": [
                {"worker_id": e.worker_id, "name": e.name, "used_gb": e.used_gb, "usable_gb": e.usable_gb}
                for e in entries
            ],
        }

    # -- alerts --

    def _alerts(self, now: datetime, workers: Any, fits: Any, failures: Any, queued: Any) -> list[ov.Alert]:
        """Alerts from the reads that worked. A failed read contributes no Alert of its kind."""
        try:
            days = self._days_left(now)
        except Exception:  # noqa: BLE001 - an unreadable certificate raises no Alert
            days = None
        snapshot = ov.AlertSnapshot(
            now,
            [
                ov.WorkerFact(w["id"], w["name"], w["state"], w["last_heartbeat_at"], w["update_state"])
                for w in workers or []
            ],
            [ov.FitFact(f["worker_id"], f["worker_name"], f["model"], f["fit_status"], f["at"]) for f in fits or []],
            [
                ov.FailureFact(x["source"], x["worker_id"], x["worker_name"], x["state"], x["at"], x["model"], x["result_code"])
                for x in failures or []
            ],
            [ov.QueuedFact(q["model"], q["count"], q["oldest_created_at"]) for q in queued or []],
            days,
        )
        return ov.derive_alerts(snapshot)


def build_router(
    reader: OverviewReader,
    *,
    admin_dependency: Optional[Callable[..., Any]] = None,
    service: Optional[OverviewService] = None,
) -> APIRouter:
    if admin_dependency is None:
        from server.auth.ip_allowlist import _default_admin_dependency  # noqa: PLC0415

        admin_dependency = _default_admin_dependency()
    overview = service or OverviewService(reader)
    router = APIRouter(tags=["pleiades"])

    @router.get(ROUTE)
    async def get_overview(
        range: str = Query(ov.DEFAULT_RANGE, max_length=16), actor: str = Depends(admin_dependency)  # noqa: A002
    ) -> dict[str, Any]:
        try:
            chart_range = ov.parse_range(range)
        except ValueError as exc:
            raise HTTPException(400, detail={"code": "invalid_request", "message": str(exc)}) from None
        return await overview.get(chart_range)

    return router
