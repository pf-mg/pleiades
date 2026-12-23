"""Admission of a request by quota.

``admit`` is a pure function. It receives the state read from the database and the workers and returns one of:

* ``normal`` (priority 0): the person is inside every window limit, so the job goes ahead of any over-quota job;
* ``low`` (priority 10): over a limit while idle hardware exists (a healthy worker with a free slot for the model and
  no inside-quota job waiting);
* ``wait_low``: over a limit with no idle hardware and ``PLEIADES_OVER_QUOTA_MODE=wait``. The job waits in the queue
  with low priority for ``PLEIADES_LOW_PRIORITY_WAIT_SECONDS``, then the request ends with ``quota_wait_timeout``;
* ``reject``: over a limit with no idle hardware and ``PLEIADES_OVER_QUOTA_MODE=reject``. The answer is 429 with
  ``Retry-After`` and ``quota_exceeded``.

``Retry-After`` is the time until the most restrictive exceeded window drops below its limit, at least 60 s.
``AdmissionService`` reads the state. The module does not import the gateway, so it can be tested alone.
"""

from __future__ import annotations

import logging
import math
import os
from dataclasses import dataclass, replace
from datetime import datetime, timedelta, timezone
from typing import Any, Awaitable, Callable, Mapping, Optional, Sequence
from zoneinfo import ZoneInfo

from server.quotas.ledger import FIVE_HOURS, WINDOWS, UsageLedger, window_starts
from server.quotas.limits import QuotaService, WindowStatus
from server.quotas.weights import AUTO_MODEL, OWN_GPU_PREFIX, weight
from server.scheduler.queue import LOW_PRIORITY, NORMAL_PRIORITY

logger = logging.getLogger(__name__)

NORMAL = "normal"
LOW = "low"
WAIT_LOW = "wait_low"
REJECT = "reject"

MODE_REJECT = "reject"
MODE_WAIT = "wait"
DEFAULT_WAIT_SECONDS = 120.0
MIN_RETRY_AFTER_SECONDS = 60

PRIORITY_KEY = "pleiades_priority"
WAIT_KEY = "pleiades_wait_seconds"
RETRY_AFTER_KEY = "pleiades_retry_after"
RESERVATION_KEY = "pleiades_reservation_id"


@dataclass(frozen=True)
class WindowState:
    used: float
    limit: Optional[float]
    frees_in: float = 0.0

    @property
    def exceeded(self) -> bool:
        return self.limit is not None and self.used >= self.limit


@dataclass(frozen=True)
class AdmissionState:
    windows: Mapping[str, WindowState]
    idle_hardware: bool
    mode: str = MODE_REJECT
    wait_seconds: float = DEFAULT_WAIT_SECONDS


@dataclass(frozen=True)
class Admission:
    kind: str
    priority: int
    retry_after: Optional[int] = None
    wait_seconds: Optional[float] = None
    reservation_id: Optional[int] = None


def retry_after_seconds(windows: Mapping[str, WindowState]) -> int:
    longest = max((w.frees_in for w in windows.values() if w.exceeded), default=0.0)
    return max(MIN_RETRY_AFTER_SECONDS, math.ceil(longest))


def admit(state: AdmissionState) -> Admission:
    if not any(w.exceeded for w in state.windows.values()):
        return Admission(NORMAL, NORMAL_PRIORITY)
    retry_after = retry_after_seconds(state.windows)
    if state.idle_hardware:
        return Admission(LOW, LOW_PRIORITY, retry_after)
    if state.mode == MODE_WAIT:
        return Admission(WAIT_LOW, LOW_PRIORITY, retry_after, state.wait_seconds)
    return Admission(REJECT, LOW_PRIORITY, retry_after)


def over_quota_mode(env: Optional[Mapping[str, str]] = None) -> str:
    env = os.environ if env is None else env
    raw = (env.get("PLEIADES_OVER_QUOTA_MODE") or MODE_REJECT).strip().lower()
    if raw not in (MODE_REJECT, MODE_WAIT):
        raise ValueError("PLEIADES_OVER_QUOTA_MODE must be 'reject' or 'wait'")
    return raw


def low_priority_wait_seconds(env: Optional[Mapping[str, str]] = None) -> float:
    env = os.environ if env is None else env
    raw = env.get("PLEIADES_LOW_PRIORITY_WAIT_SECONDS")
    if raw is None or not raw.strip():
        return DEFAULT_WAIT_SECONDS
    try:
        value = float(raw)
    except ValueError:
        raise ValueError("PLEIADES_LOW_PRIORITY_WAIT_SECONDS must be a number of seconds") from None
    if value != value or value < 0 or value == float("inf"):
        raise ValueError("PLEIADES_LOW_PRIORITY_WAIT_SECONDS must be a finite number that is not negative")
    return value


def _next_boundary(window: str, now: datetime, zone: ZoneInfo) -> datetime:
    start = window_starts(now, zone)[window]
    if window == "week":
        return start + timedelta(days=7)
    year, month = (start.year + 1, 1) if start.month == 12 else (start.year, start.month + 1)
    return start.replace(year=year, month=month)


def seconds_until_free(
    window: str,
    status: WindowStatus,
    events: Sequence[tuple[datetime, float]],
    now: datetime,
    zone: ZoneInfo,
) -> float:
    """Seconds until ``status`` drops below its limit. ``events`` are the 5 h usage rows, oldest first."""
    if not status.exceeded or status.limit is None:
        return 0.0
    if window != "5h":
        return max((_next_boundary(window, now, zone).astimezone(timezone.utc) - now).total_seconds(), 0.0)
    remaining = status.used
    for at, weighted in events:
        remaining -= weighted
        if remaining < status.limit:
            return max((at + FIVE_HOURS - now).total_seconds(), 0.0)
    return FIVE_HOURS.total_seconds()


IdleProbe = Callable[[str], Awaitable[bool]]
MultiplierOf = Callable[[str], Awaitable[float]]


class _NeedIdle(Exception):
    """Raised inside the admission transaction when the decision needs the (async) idle-hardware probe."""


class AdmissionService:
    """Decides a chat request and, when it is admitted, holds its reservation in the same database transaction.

    The store reads the settled usage and the held reservations of the user under the per-user lock, calls the
    decision below, and inserts the ``held`` row. The decision is synchronous (it runs in the store's thread), so the
    two asynchronous reads it can need are made outside the transaction:

    * the idle-hardware probe: only an over-quota request needs it. The first attempt raises ``_NeedIdle`` (which rolls
      the transaction back, nothing is held), the probe runs, and the admission runs again;
    * the 5 h usage rows for ``Retry-After``: read after the reservation, only for an over-quota request.
    """

    def __init__(
        self,
        quota: QuotaService,
        ledger: UsageLedger,
        idle: IdleProbe,
        reservations: Any,
        multiplier_of: Optional[MultiplierOf] = None,
        *,
        mode: str = MODE_REJECT,
        wait_seconds: float = DEFAULT_WAIT_SECONDS,
        in_flight_cap: Optional[int] = None,
        clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
    ) -> None:
        from server.quotas.reservations import max_inflight_per_user  # noqa: PLC0415 - reservations imports this module

        self._quota = quota
        self._ledger = ledger
        self._idle = idle
        self._reservations = reservations
        self._multiplier_of = multiplier_of
        self._mode = mode
        self._wait_seconds = wait_seconds
        self._in_flight_cap = in_flight_cap or max_inflight_per_user()
        self._clock = clock

    async def decide(
        self, user_id: str, model: str, now: Optional[datetime] = None, *, token_estimate: int = 0
    ) -> Admission:
        """Admission of ``user_id`` for ``model``. An admitted request has ``reservation_id`` set.

        ``token_estimate`` is the Token_Estimate of the request. It is multiplied by the weight that applies now. A
        database failure propagates: the caller must not admit a request that holds no reservation.
        """
        from server.quotas.reservations import (  # noqa: PLC0415 - reservations imports this module
            admit_with_reservation,
            estimated_weighted_tokens,
            in_flight_ok,
        )

        if model.startswith(OWN_GPU_PREFIX):
            return Admission(NORMAL, NORMAL_PRIORITY)
        now = now or self._clock()
        limits = await self._quota.limits_for(user_id)
        multiplier = 1.0 if model == AUTO_MODEL or self._multiplier_of is None else await self._multiplier_of(model)
        estimated = estimated_weighted_tokens(token_estimate, weight(user_id, model, None, multiplier))
        zone = self._ledger.zone
        starts = window_starts(now, zone)
        idle: list[bool] = []
        seen: dict[str, Any] = {}

        def decision(settled: Mapping[str, float], held_total: float, held_count: int) -> Admission:
            totals = {window: settled[window] + held_total for window in WINDOWS}
            over = any(limits[w] is not None and totals[w] >= limits[w] for w in WINDOWS)
            if over and not idle and in_flight_ok(held_count, self._in_flight_cap):
                raise _NeedIdle
            windows = {
                window: WindowState(
                    settled[window],
                    limits[window],
                    seconds_until_free(
                        window, WindowStatus(totals[window], limits[window], starts[window]), [], now, zone
                    ),
                )
                for window in WINDOWS
            }
            seen["settled"] = dict(settled)
            seen["held"] = held_total
            return admit_with_reservation(
                AdmissionState(windows, bool(idle and idle[0]), self._mode, self._wait_seconds),
                {window: held_total for window in WINDOWS},
                held_count=held_count,
                in_flight_cap=self._in_flight_cap,
            )

        try:
            reserved = await self._reservations.reserve(user_id, estimated, decision, now)
        except _NeedIdle:
            idle.append(await self._idle(model))
            reserved = await self._reservations.reserve(user_id, estimated, decision, now)
        admission = reserved.admission
        if admission.kind in (LOW, WAIT_LOW, REJECT):
            admission = await self._with_retry_after(admission, user_id, limits, seen, now)
        return replace(admission, reservation_id=reserved.reservation_id) if reserved.reservation_id else admission

    async def _with_retry_after(
        self,
        admission: Admission,
        user_id: str,
        limits: Mapping[str, Optional[float]],
        seen: Mapping[str, Any],
        now: datetime,
    ) -> Admission:
        """``Retry-After`` with the 5 h usage rows. The decision ran in a synchronous callback and could not read them.

        The 5 h window frees when enough settled rows age out. A window held over its limit only by reservations has
        no known free time (they settle when their jobs end), so it gets the 60 s minimum.
        """
        settled, held = seen["settled"], seen["held"]
        zone = self._ledger.zone
        starts = window_starts(now, zone)
        windows: dict[str, WindowState] = {}
        for window in WINDOWS:
            total = settled[window] + held
            if window == "5h":
                events = await self._safe_events(user_id, now)
                frees = (
                    seconds_until_free("5h", WindowStatus(settled["5h"], limits["5h"], starts["5h"]), events, now, zone)
                    if events is not None
                    else FIVE_HOURS.total_seconds()
                )
            else:
                frees = seconds_until_free(window, WindowStatus(total, limits[window], starts[window]), [], now, zone)
            windows[window] = WindowState(total, limits[window], frees)
        if not any(w.exceeded for w in windows.values()):
            return admission
        return replace(admission, retry_after=retry_after_seconds(windows))

    async def _safe_events(self, user_id: str, now: datetime) -> Optional[list[tuple[datetime, float]]]:
        try:
            return await self._ledger.events_5h(user_id, now)
        except Exception:  # noqa: BLE001 - Retry-After is advice; the reservation is already held
            logger.exception("5 h usage could not be read for Retry-After")
            return None


_active: Optional[AdmissionService] = None


def set_active_admission(service: Optional[AdmissionService]) -> None:
    global _active
    _active = service


def active_admission() -> Optional[AdmissionService]:
    return _active
