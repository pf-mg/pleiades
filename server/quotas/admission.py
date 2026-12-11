"""Admission of a request by quota (Requirements 13.3, 13.4 and 13.5).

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
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Awaitable, Callable, Mapping, Optional, Sequence
from zoneinfo import ZoneInfo

from server.quotas.ledger import FIVE_HOURS, WINDOWS, UsageLedger, window_starts
from server.quotas.limits import QuotaService, WindowStatus
from server.quotas.weights import OWN_GPU_PREFIX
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


class AdmissionService:
    def __init__(
        self,
        quota: QuotaService,
        ledger: UsageLedger,
        idle: IdleProbe,
        *,
        mode: str = MODE_REJECT,
        wait_seconds: float = DEFAULT_WAIT_SECONDS,
        clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
    ) -> None:
        self._quota = quota
        self._ledger = ledger
        self._idle = idle
        self._mode = mode
        self._wait_seconds = wait_seconds
        self._clock = clock

    async def decide(self, email: str, model: str, now: Optional[datetime] = None) -> Admission:
        if model.startswith(OWN_GPU_PREFIX):
            return Admission(NORMAL, NORMAL_PRIORITY)
        now = now or self._clock()
        statuses = await self._quota.status(email, now)
        if not any(s.exceeded for s in statuses.values()):
            return Admission(NORMAL, NORMAL_PRIORITY)
        events = await self._ledger.events_5h(email, now) if statuses["5h"].exceeded else []
        windows = {
            window: WindowState(
                statuses[window].used,
                statuses[window].limit,
                seconds_until_free(window, statuses[window], events, now, self._ledger.zone),
            )
            for window in WINDOWS
        }
        return admit(AdmissionState(windows, await self._idle(model), self._mode, self._wait_seconds))


_active: Optional[AdmissionService] = None


def set_active_admission(service: Optional[AdmissionService]) -> None:
    global _active
    _active = service


def active_admission() -> Optional[AdmissionService]:
    return _active
