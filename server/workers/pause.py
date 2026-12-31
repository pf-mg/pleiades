"""Pure rules of the timed pause (spec worker-model-push-and-panel, Requirement 24).

A Timed_Pause has one Pause_Duration from a fixed list (30 minutes to 8 hours) and a Pause_Deadline that only the
Gateway clock sets, tests and reports. Nothing here takes a time from a worker, a browser or a request.
"""

from __future__ import annotations

import math
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Final, Mapping, Optional, Union

ALLOWED_PAUSE_SECONDS: Final[tuple[int, ...]] = (1800, 3600, 7200, 14400, 28800)
MIN_PAUSE_SECONDS: Final[int] = 1800
MAX_PAUSE_SECONDS: Final[int] = 28800
PAUSED_BY_OWNER: Final = "owner"
PAUSED_BY_ADMIN: Final = "admin"
PAUSERS: Final[tuple[str, ...]] = (PAUSED_BY_OWNER, PAUSED_BY_ADMIN)

PAUSE_DURATION_REQUIRED: Final = "pause_duration_required"
INVALID_PAUSE_DURATION: Final = "invalid_pause_duration"
ALREADY_PAUSED: Final = "already_paused"
PAUSE_SET_BY_ADMIN: Final = "pause_set_by_admin"
PAUSE_COLUMNS_SQL: Final = "pause_started_at, pause_duration_seconds, paused_until, paused_by"

SERVING_SQL: Final = "{a}.state = 'online' AND ({a}.paused_until IS NULL OR {a}.paused_until <= now())"
NOT_PAUSED_SQL: Final = "({a}.paused_until IS NULL OR {a}.paused_until <= now())"


def serving_sql(alias: str = "w") -> str:
    """The one capacity rule in SQL: state ``online`` and no active Pause_State, on the database clock."""
    return SERVING_SQL.format(a=alias)


def not_paused_sql(alias: str = "w") -> str:
    return NOT_PAUSED_SQL.format(a=alias)


@dataclass(frozen=True, slots=True)
class PauseError:
    code: str


def validate_pause_duration(seconds: object) -> Union[int, PauseError]:
    """The value when it is an ``int`` from 30 minutes to 8 hours inclusive. ``None`` and every other value are refused with a code."""
    if seconds is None:
        return PauseError(PAUSE_DURATION_REQUIRED)
    if isinstance(seconds, bool) or not isinstance(seconds, int) or not MIN_PAUSE_SECONDS <= seconds <= MAX_PAUSE_SECONDS:
        return PauseError(INVALID_PAUSE_DURATION)
    return seconds


def pause_deadline(gateway_now: datetime, duration_seconds: int) -> datetime:
    return gateway_now + timedelta(seconds=duration_seconds)


@dataclass(frozen=True, slots=True)
class PauseStatus:
    active: bool
    remaining_seconds: int


def _remaining(deadline: datetime, now: datetime, duration_seconds: int) -> int:
    return max(0, min(duration_seconds, math.ceil((deadline - now).total_seconds())))


def pause_status(started_at: datetime, duration_seconds: int, now: datetime) -> PauseStatus:
    deadline = pause_deadline(started_at, duration_seconds)
    return PauseStatus(started_at <= now < deadline, _remaining(deadline, now, duration_seconds))


def _utc(value: datetime) -> datetime:
    return value if value.tzinfo is not None else value.replace(tzinfo=timezone.utc)


def parse_time(value: Any) -> Optional[datetime]:
    if isinstance(value, datetime):
        return _utc(value)
    if isinstance(value, str) and value:
        try:
            return _utc(datetime.fromisoformat(value))
        except ValueError:
            return None
    return None


@dataclass(frozen=True, slots=True)
class PauseState:
    """What the Gateway stores about the one Timed_Pause of a worker."""

    paused_by: str
    started_at: datetime
    duration_seconds: int
    paused_until: datetime

    def active(self, now: datetime) -> bool:
        return now < self.paused_until

    def remaining(self, now: datetime) -> int:
        return _remaining(self.paused_until, now, self.duration_seconds)

    def body(self, now: datetime) -> dict[str, Any]:
        return {
            "paused_by": self.paused_by,
            "started_at": self.started_at.isoformat(),
            "duration_seconds": self.duration_seconds,
            "paused_until": self.paused_until.isoformat(),
            "remaining_seconds": self.remaining(now),
        }


def pause_state_from_row(row: Mapping[str, Any]) -> Optional[PauseState]:
    """The Pause_State of a worker row, or ``None`` when the four columns do not hold a whole one."""
    started, until = parse_time(row.get("pause_started_at")), parse_time(row.get("paused_until"))
    duration, by = row.get("pause_duration_seconds"), row.get("paused_by")
    if started is None or until is None or by not in PAUSERS or isinstance(duration, bool) or not isinstance(duration, int):
        return None
    return PauseState(str(by), started, duration, until)


def active_pause(row: Mapping[str, Any], now: datetime) -> Optional[PauseState]:
    state = pause_state_from_row(row)
    return state if state is not None and state.active(_utc(now)) else None


def is_serving(state: Optional[str], paused_until: Any, now: datetime) -> bool:
    """Python mirror of ``serving_sql``: the worker is ``online`` and its deadline, if any, has passed."""
    until = parse_time(paused_until)
    return state == "online" and (until is None or until <= _utc(now))


def pause_state_message(state: Optional[PauseState], now: datetime) -> dict[str, Any]:
    """The ``pause_state`` body for a worker: the pause when it is active, else ``{paused: false}``; always ``server_time``."""
    now = _utc(now)
    if state is None or not state.active(now):
        return {"paused": False, "server_time": now.isoformat()}
    return {
        "paused": True,
        "paused_by": state.paused_by,
        "duration_seconds": state.duration_seconds,
        "paused_until": state.paused_until.isoformat(),
        "remaining_seconds": state.remaining(now),
        "server_time": now.isoformat(),
    }


WORKER_NOT_FOUND: Final = "worker_not_found"
WORKER_REVOKED: Final = "worker_revoked"


@dataclass(frozen=True, slots=True)
class PauseApplied:
    """A pause that was set (or, for an end, the pause that was cleared: ``state`` is ``None`` when none was active)."""

    state: Optional[PauseState]
    server_time: datetime


@dataclass(frozen=True, slots=True)
class PauseRefusal:
    code: str
    server_time: datetime
    state: Optional[PauseState] = None


@dataclass(frozen=True, slots=True)
class ExpiredPause:
    worker_id: str
    state: PauseState


__all__ = [
    "ALLOWED_PAUSE_SECONDS",
    "ExpiredPause",
    "PauseApplied",
    "PauseRefusal",
    "MAX_PAUSE_SECONDS",
    "MIN_PAUSE_SECONDS",
    "PauseError",
    "PauseState",
    "PauseStatus",
    "active_pause",
    "is_serving",
    "pause_deadline",
    "pause_state_from_row",
    "pause_state_message",
    "pause_status",
    "serving_sql",
    "validate_pause_duration",
]
