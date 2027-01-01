"""Circuit breaker and periodic probe of a Backend_Instance (requirements 15.6, 15.7).

``CircuitBreaker`` is a pure state machine driven by an injected clock, so it can be tested without a network:

* closed: the instance is ``available``. Failures are kept for ``window_seconds``; when ``failures`` of them
  fall inside the window, the breaker opens.
* open: the instance is ``unavailable`` and stays so until a probe succeeds. Calls are not counted here.
  A probe becomes due every ``probe_seconds``.
* half-open: a probe is in flight. Success closes the breaker (history cleared); failure reopens it and
  restarts the probe interval.

``run_probe_loop`` is the asynchronous driver that probes open breakers at the configured interval.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections import deque
from collections.abc import Awaitable, Callable, Iterable
from typing import Optional

LOGGER = logging.getLogger(__name__)

STATE_CLOSED = "closed"
STATE_OPEN = "open"
STATE_HALF_OPEN = "half_open"

AVAILABLE = "available"
UNAVAILABLE = "unavailable"

DEFAULT_FAILURES = 3
DEFAULT_WINDOW_SECONDS = 60.0
DEFAULT_PROBE_SECONDS = 30.0


class CircuitBreaker:
    def __init__(
        self,
        failures: int = DEFAULT_FAILURES,
        window_seconds: float = DEFAULT_WINDOW_SECONDS,
        probe_seconds: float = DEFAULT_PROBE_SECONDS,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.failures = max(1, int(failures))
        self.window_seconds = float(window_seconds)
        self.probe_seconds = float(probe_seconds)
        self._clock = clock
        self._failure_times: deque[float] = deque()
        self._state = STATE_CLOSED
        self._opened_or_probed_at = 0.0

    @property
    def state(self) -> str:
        return self._state

    @property
    def status(self) -> str:
        """``available`` only while closed; open and half-open are ``unavailable``."""
        return AVAILABLE if self._state == STATE_CLOSED else UNAVAILABLE

    @property
    def available(self) -> bool:
        return self._state == STATE_CLOSED

    def _prune(self, now: float) -> None:
        while self._failure_times and now - self._failure_times[0] >= self.window_seconds:
            self._failure_times.popleft()

    def record_failure(self) -> str:
        """Count a failed call. Ignored while open or half-open. Returns the new status."""
        if self._state != STATE_CLOSED:
            return self.status
        now = self._clock()
        self._failure_times.append(now)
        self._prune(now)
        if len(self._failure_times) >= self.failures:
            self._open(now)
        return self.status

    def record_success(self) -> str:
        """A successful call while closed does not change the state. Returns the status."""
        return self.status

    def probe_due(self) -> bool:
        """True when the breaker is open and the probe interval has elapsed."""
        if self._state != STATE_OPEN:
            return False
        return self._clock() - self._opened_or_probed_at >= self.probe_seconds

    def begin_probe(self) -> bool:
        """Move open to half-open when a probe is due. Returns whether the probe may start."""
        if not self.probe_due():
            return False
        self._state = STATE_HALF_OPEN
        return True

    def record_probe(self, ok: bool) -> str:
        """Record a probe result. Only open or half-open breakers react. Returns the new status."""
        if self._state == STATE_CLOSED:
            return self.status
        if ok:
            self._state = STATE_CLOSED
            self._failure_times.clear()
        else:
            self._open(self._clock())
        return self.status

    def reset(self) -> None:
        self._state = STATE_CLOSED
        self._failure_times.clear()

    def _open(self, now: float) -> None:
        self._state = STATE_OPEN
        self._opened_or_probed_at = now
        self._failure_times.clear()


ProbeFn = Callable[[], Awaitable[bool]]
ChangeFn = Callable[[str, str], Awaitable[None] | None]


async def probe_once(
    breakers: dict[str, CircuitBreaker],
    probe: Callable[[str], Awaitable[bool]],
    on_change: Optional[ChangeFn] = None,
) -> list[str]:
    """Probe every open breaker whose interval elapsed. Returns the keys that were restored."""
    restored: list[str] = []
    for key, breaker in list(breakers.items()):
        if not breaker.begin_probe():
            continue
        try:
            ok = bool(await probe(key))
        except Exception as exc:  # a probe error is a failed probe
            LOGGER.debug("backend probe failed: %s", type(exc).__name__)
            ok = False
        breaker.record_probe(ok)
        if ok:
            restored.append(key)
            if on_change is not None:
                result = on_change(key, AVAILABLE)
                if result is not None:
                    await result
    return restored


async def run_probe_loop(
    breakers: Callable[[], dict[str, CircuitBreaker]],
    probe: Callable[[str], Awaitable[bool]],
    interval_seconds: float = DEFAULT_PROBE_SECONDS,
    on_change: Optional[ChangeFn] = None,
    stop: Optional[asyncio.Event] = None,
) -> None:
    """Run ``probe_once`` every ``interval_seconds`` until ``stop`` is set or the task is cancelled."""
    stop = stop or asyncio.Event()
    while not stop.is_set():
        try:
            await probe_once(breakers(), probe, on_change)
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            LOGGER.warning("backend probe loop error: %s", type(exc).__name__)
        try:
            await asyncio.wait_for(stop.wait(), timeout=interval_seconds)
        except asyncio.TimeoutError:
            pass


def available_keys(breakers: Iterable[tuple[str, CircuitBreaker]]) -> list[str]:
    return [key for key, breaker in breakers if breaker.available]
