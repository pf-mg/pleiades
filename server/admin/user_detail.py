"""What the Panel shows about one user (User_Detail, Requirement 14).

The answer joins the identity snapshot (with the key metadata the Gateway last saw), the used and limit of each
quota window, the live in-flight reservations, the possible duplicate accounts and the latest audit events about the
user. A user with usage or an override and no identity record is "unknown" (``known`` false), not an error. A
user id with none of these is ``None``: the route answers 404 ``not_found``.

Nothing here reads a key, a prompt or a payload.
"""

from __future__ import annotations

import logging
from datetime import datetime, timezone
from typing import Any, Mapping, Optional
from zoneinfo import ZoneInfo

from server.admin.reader import PanelReader
from server.admin.usage_query import UsageFilter
from server.quotas.ledger import WINDOWS, window_starts

logger = logging.getLogger(__name__)

AUDIT_LIMIT = 20
AUDIT_ACTIONS = ("quota.override_set", "quota.override_deleted")


def quota_windows(
    row: Mapping[str, Any], defaults: Mapping[str, Optional[float]], zone: ZoneInfo, now: datetime
) -> tuple[dict[str, dict[str, Any]], dict[str, Optional[float]]]:
    """Used and limit of each window for one list row (``used`` and ``override``), and the effective limits."""
    starts = window_starts(now, zone)
    override = row.get("override") or {}
    windows: dict[str, dict[str, Any]] = {}
    limits: dict[str, Optional[float]] = {}
    for window in WINDOWS:
        limit = override.get(window)
        limit = defaults[window] if limit is None else limit
        used = row["used"][window]
        limits[window] = limit
        windows[window] = {
            "used": used,
            "limit": limit,
            "remaining": None if limit is None else max(limit - used, 0.0),
            "exceeded": limit is not None and used >= limit,
            "window_start": starts[window].astimezone(timezone.utc).isoformat().replace("+00:00", "Z"),
        }
    return windows, limits


async def _audit_events(audit_log: Any, user_id: str) -> dict[str, Any]:
    if audit_log is None or not hasattr(audit_log, "query"):
        return {"available": False, "records": []}
    try:
        records = await audit_log.query(target=user_id, actions=AUDIT_ACTIONS, limit=AUDIT_LIMIT)
    except Exception:  # noqa: BLE001 - the detail is still useful without its history
        logger.exception("audit events of a user could not be read")
        return {"available": False, "records": []}
    out = []
    for record in records:
        out.append(
            {
                "id": record.id,
                "at": record.at.astimezone(timezone.utc).isoformat().replace("+00:00", "Z") if record.at else None,
                "actor": record.actor,
                "action": record.action,
                "target": record.target,
                "result": record.result,
                "details": dict(record.details or {}),
            }
        )
    return {"available": True, "records": out}


async def user_detail(
    user_id: str,
    *,
    reader: PanelReader,
    defaults: Mapping[str, Optional[float]],
    zone: ZoneInfo,
    audit_log: Any = None,
    now: Optional[datetime] = None,
) -> Optional[dict[str, Any]]:
    """The extra fields of ``GET /pleiades/admin/quotas/{user_id}``, or ``None`` when the Gateway knows nothing of it."""
    now = now or datetime.now(timezone.utc)
    rows, _ = await reader.identities_page(UsageFilter(user_id=user_id, page_size=1), now)
    identity = await reader.identity_detail(user_id)
    if not rows and identity is None:
        return None
    row = rows[0] if rows else {"used": {name: 0.0 for name in WINDOWS}, "override": None}
    windows, limits = quota_windows(row, defaults, zone, now)
    aliases = await reader.alias_groups()
    return {
        "known": identity is not None,
        "identity": (
            {k: identity[k] for k in ("email", "name", "first_seen_at", "last_seen_at")} if identity is not None else None
        ),
        "key": identity["key"] if identity is not None else None,
        "windows": windows,
        "limits": limits,
        "in_flight": await reader.in_flight(user_id, now),
        "duplicates": aliases.get(user_id, []),
        "audit": await _audit_events(audit_log, user_id),
    }
