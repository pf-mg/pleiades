"""Timed pause of the worker (spec worker-model-push-and-panel, Requirement 24): duration tokens and the stored record.

The worker bundle does not import ``server/``, so the fixed list is defined here again. A unit test asserts that it
equals the one of ``server/workers/pause.py``.

The Gateway sets every deadline. The worker stores the deadline it was told, in UTC on the Gateway clock, with the
difference between the Gateway clock and its own clock, so that it can estimate the time left while it is offline.
"""
from __future__ import annotations

import json
import math
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Optional

ALLOWED_PAUSE_SECONDS: tuple[int, ...] = (1800, 3600, 7200, 14400, 28800)
MAX_PAUSE_SECONDS = 28800
_TOKENS: dict[str, int] = {"30m": 1800, "1h": 3600, "2h": 7200, "4h": 14400, "8h": 28800}
DURATION_TOKENS: tuple[str, ...] = tuple(_TOKENS)
CONFIG_KEY = "pause"


def parse_duration_token(raw: object) -> Optional[int]:
    """Seconds for exactly ``30m``, ``1h``, ``2h``, ``4h`` or ``8h`` (case-sensitive), else ``None``."""
    return _TOKENS.get(raw) if isinstance(raw, str) else None


def format_duration_token(seconds: object) -> Optional[str]:
    if isinstance(seconds, bool) or not isinstance(seconds, int):
        return None
    return next((token for token, value in _TOKENS.items() if value == seconds), None)


@dataclass(frozen=True)
class PauseRecord:
    until: datetime  # the Pause_Deadline, UTC, Gateway clock
    duration_seconds: int
    clock_offset_seconds: float  # Gateway clock minus local clock when the record was stored


def _utc_time(value: Any) -> Optional[datetime]:
    if not isinstance(value, str):
        return None
    try:
        parsed = datetime.fromisoformat(value)
    except ValueError:
        return None
    return parsed.astimezone(timezone.utc) if parsed.tzinfo is not None else None


def serialize_pause_record(record: PauseRecord) -> dict[str, Any]:
    return {
        "until": record.until.astimezone(timezone.utc).isoformat(),
        "duration_seconds": record.duration_seconds,
        "clock_offset_seconds": record.clock_offset_seconds,
    }


def parse_pause_record(raw: Any) -> Optional[PauseRecord]:
    """The record, or ``None`` for anything that is not a whole valid one (it then defers to the Gateway)."""
    if isinstance(raw, str):
        try:
            raw = json.loads(raw)
        except ValueError:
            return None
    if not isinstance(raw, dict):
        return None
    until = _utc_time(raw.get("until"))
    duration, offset = raw.get("duration_seconds"), raw.get("clock_offset_seconds")
    if until is None or isinstance(duration, bool) or duration not in ALLOWED_PAUSE_SECONDS:
        return None
    if isinstance(offset, bool) or not isinstance(offset, (int, float)) or not math.isfinite(offset):
        return None
    return PauseRecord(until, int(duration), float(offset))


def record_from_gateway(until: str, duration_seconds: object, server_time: str, local_now: datetime) -> Optional[PauseRecord]:
    """Build the record from what the Gateway said. ``None`` when a field is missing or not valid."""
    deadline, server = _utc_time(until), _utc_time(server_time)
    if deadline is None or server is None:
        return None
    return parse_pause_record(
        {"until": deadline.isoformat(), "duration_seconds": duration_seconds, "clock_offset_seconds": (server - local_now).total_seconds()}
    )


def remaining_seconds(record: PauseRecord, local_now: datetime) -> int:
    """Seconds left by the stored offset: ``until`` minus (local clock plus offset), within ``[0, duration]``."""
    left = math.ceil((record.until - local_now).total_seconds() - record.clock_offset_seconds)
    return max(0, min(record.duration_seconds, left))


def pause_active(record: Optional[PauseRecord], local_now: datetime) -> bool:
    return record is not None and remaining_seconds(record, local_now) > 0


def format_remaining(seconds: int) -> str:
    """``1 h 30 min``, ``45 min`` or ``30 s``: the time left, for the command line."""
    seconds = max(0, int(seconds))
    hours, rest = divmod(seconds, 3600)
    minutes = rest // 60
    if hours:
        return f"{hours} h {minutes} min" if minutes else f"{hours} h"
    return f"{minutes} min" if minutes else f"{rest} s"


def local_end_time(record: PauseRecord) -> datetime:
    """The deadline on the local clock, for display: the Gateway deadline minus the stored offset."""
    return record.until - timedelta(seconds=record.clock_offset_seconds)