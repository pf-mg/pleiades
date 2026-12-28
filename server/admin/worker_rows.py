"""Fields that the Cluster route and the Worker_Detail route add to a worker row (spec worker-model-push-and-panel,
Requirements 16.10 and 17.11).

Pure functions. A row from the reader carries the stored columns; the Gateway clock decides whether a pause is active.
"""

from __future__ import annotations

import math
from datetime import datetime, timezone
from typing import Any, Mapping, Optional

from server.governance.allocation import parse_hardware
from server.workers.model_operations import ModelOperation

PAUSE_COLUMNS = ("pause_started_at", "pause_duration_seconds", "paused_until", "paused_by")
USE_SCOPES: Mapping[str, str] = {"private": "owner", "shared": "cluster"}


def _parse(value: Any) -> Optional[datetime]:
    if isinstance(value, datetime):
        parsed = value
    elif isinstance(value, str) and value:
        try:
            parsed = datetime.fromisoformat(value)
        except ValueError:
            return None
    else:
        return None
    return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=timezone.utc)


def pause_summary(row: Mapping[str, Any], now: datetime) -> Optional[dict[str, Any]]:
    """The active pause of a worker, or ``None`` when it has none or its deadline has passed on the Gateway clock."""
    until = _parse(row.get("paused_until"))
    if until is None or until <= now:
        return None
    started = _parse(row.get("pause_started_at"))
    return {
        "paused_by": row.get("paused_by"),
        "started_at": started.isoformat() if started else None,
        "paused_until": until.isoformat(),
        "duration_seconds": row.get("pause_duration_seconds"),
        "remaining_seconds": max(0, math.ceil((until - now).total_seconds())),
    }


def push_progress(operation: Optional[ModelOperation]) -> Optional[dict[str, Any]]:
    """The progress of an Active_Push: the figures of the operation and a whole percent (``None`` without a total)."""
    if operation is None:
        return None
    done, total = operation.bytes_done, operation.bytes_total
    percent = None if not total or done is None else max(0, min(100, int(done * 100 // total)))
    return {
        "operation_id": operation.id,
        "model": operation.model,
        "state": operation.state,
        "bytes_done": done,
        "bytes_total": total,
        "percent": percent,
    }


def vram_figures(worker_id: str, hardware: Any, reserve_gb: float = 0.0) -> dict[str, float]:
    """Total, used and usable VRAM over every GPU. Used is total minus free of the latest heartbeat."""
    parsed = parse_hardware(worker_id, hardware)
    return {
        "total_gb": parsed.total_gb,
        "used_gb": parsed.total_gb - parsed.free_gb,
        "usable_gb": parsed.usable_gb(reserve_gb),
    }


def use_scope(row: Mapping[str, Any]) -> Optional[str]:
    """``owner`` or ``cluster`` for a worker with an Owner, ``None`` for a worker without one."""
    if not row.get("owner_user_id"):
        return None
    return USE_SCOPES.get(str(row.get("sharing")))


def update_fields(row: Mapping[str, Any], summary: Optional[Mapping[str, Any]]) -> dict[str, Any]:
    """Agent_Version and Update_State, from the live summary when there is one and from the stored columns otherwise."""
    if summary is None:
        return {
            "agent_version": row.get("agent_version"),
            "update_state": row.get("update_state") or "current",
            "outdated": False,
            "last_update_attempt": None,
        }
    return {
        "agent_version": summary.get("agent_version"),
        "update_state": summary["update_state"],
        "outdated": bool(summary.get("outdated")),
        "last_update_attempt": summary.get("last_attempt"),
    }


def enrich_cluster_row(
    row: dict[str, Any],
    *,
    summary: Optional[Mapping[str, Any]],
    installed_count: Optional[int],
    active_push: Optional[ModelOperation],
    now: datetime,
    reserve_gb: float = 0.0,
) -> dict[str, Any]:
    """Add the fields of Requirement 16.10 to a row, and replace the raw pause columns by ``pause``."""
    pause = pause_summary(row, now)
    for column in PAUSE_COLUMNS:
        row.pop(column, None)
    row.update(update_fields(row, summary))
    row["installed_models"] = installed_count
    row["active_push"] = push_progress(active_push)
    row["vram"] = vram_figures(str(row.get("id") or ""), row.get("hardware"), reserve_gb)
    row["pause"] = pause
    return row
