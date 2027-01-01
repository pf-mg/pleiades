"""In-flight limiter: a non-blocking counter bounded by a concurrency limit.

One limiter guards one backend instance (Backend_Concurrency_Limit). The pure ``has_room`` check is also the
per-model concurrency test of a Worker in the scheduler, so both limits share one rule. ``try_acquire`` never
waits: on a full limiter it returns False at once. ``release`` of a slot that is not held changes nothing.
"""

from __future__ import annotations

import threading


def has_room(in_flight: int, limit: int) -> bool:
    """True while one more request fits under ``limit``."""
    return in_flight < limit


class InFlightLimiter:
    """Non-blocking in-flight counter, safe to share between threads and tasks of one event loop."""

    def __init__(self, limit: int) -> None:
        self._limit = max(0, int(limit))
        self._in_flight = 0
        self._lock = threading.Lock()

    @property
    def limit(self) -> int:
        return self._limit

    @property
    def in_flight(self) -> int:
        return self._in_flight

    def try_acquire(self) -> bool:
        with self._lock:
            if not has_room(self._in_flight, self._limit):
                return False
            self._in_flight += 1
            return True

    def release(self) -> None:
        with self._lock:
            if self._in_flight > 0:
                self._in_flight -= 1

    def set_limit(self, limit: int) -> None:
        """Change the limit. Requests already in flight are kept; new acquires see the new limit."""
        with self._lock:
            self._limit = max(0, int(limit))


__all__ = ["InFlightLimiter", "has_room"]
