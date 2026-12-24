"""Pure query builders and CSV helpers behind the Quotas page and its export.

Nothing here touches a database or the gateway. Each ``build_*_query`` returns a ``Query``: parameterized SQL text
plus its parameters. User input only ever travels as a bound parameter; the only text interpolated into SQL comes
from the closed ``SORT_KEYS`` and ``ORDERS`` tables.

* The paged user list and the export share one ``filtered`` CTE (search, sort, row number), so "which users match
  this filter, in which order" is written once. The list takes one page of it, the export takes all of it.
* A day is a day of ``PLEIADES_TIMEZONE``: the ``at`` column is converted with ``AT TIME ZONE`` and the range starts
  at local midnight, so the ``usage (at)`` and ``usage (user_id, at)`` indexes serve the range scan.
* Text sort keys use the ``C`` collation, so the order of a page does not depend on the locale of the database host.
* No query selects a payload, a prompt or a key.
"""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from typing import Any, Iterable, Mapping, Optional
from zoneinfo import ZoneInfo

from server.quotas.ledger import window_starts

SORT_KEYS = ("name", "email", "last_seen", "used_5h", "used_week", "used_month")
ORDERS = ("asc", "desc")
DEFAULT_PAGE_SIZE = 25
MAX_PAGE_SIZE = 100
MIN_DAYS = 1
MAX_DAYS = 90
MAX_EXPORT_ROWS = 100000
MAX_SEARCH_LENGTH = 200
DEFAULT_TOP = 10
MAX_TOP = 50

EXPORT_COLUMNS = ("user_id", "email", "day", "model", "requests", "input_tokens", "output_tokens", "weighted_tokens")
# A text cell that starts with one of these is read as a formula by a spreadsheet.
FORMULA_PREFIXES = ("=", "+", "-", "@", "\t", "\r")

_SORT_SQL = {
    "name": "lower(COALESCE(NULLIF(b.name, ''), b.email)) COLLATE \"C\"",
    "email": "lower(b.email) COLLATE \"C\"",
    "last_seen": "b.last_seen_at",
    "used_5h": "b.used_5h",
    "used_week": "b.used_week",
    "used_month": "b.used_month",
}


@dataclass(frozen=True)
class Query:
    sql: str
    params: dict[str, Any]


@dataclass(frozen=True)
class UsageFilter:
    """Validated parameters of the usage routes. A bad value raises ``ValueError``."""

    search: str = ""
    sort: str = "email"
    order: str = "asc"
    page: int = 1
    page_size: int = DEFAULT_PAGE_SIZE
    days: int = 7
    user_id: Optional[str] = None

    def __post_init__(self) -> None:
        if self.sort not in SORT_KEYS:
            raise ValueError(f"sort must be one of {', '.join(SORT_KEYS)}")
        if self.order not in ORDERS:
            raise ValueError("order must be asc or desc")
        if not isinstance(self.page, int) or self.page < 1:
            raise ValueError("page must be 1 or more")
        if not isinstance(self.page_size, int) or not 1 <= self.page_size <= MAX_PAGE_SIZE:
            raise ValueError(f"page_size must be from 1 to {MAX_PAGE_SIZE}")
        if not isinstance(self.days, int) or not MIN_DAYS <= self.days <= MAX_DAYS:
            raise ValueError(f"days must be from {MIN_DAYS} to {MAX_DAYS}")
        if len(self.search) > MAX_SEARCH_LENGTH:
            raise ValueError(f"search must have at most {MAX_SEARCH_LENGTH} characters")
        if self.user_id is not None:
            try:
                canonical = str(uuid.UUID(self.user_id))
            except ValueError:
                raise ValueError("user_id must be a UUID") from None
            object.__setattr__(self, "user_id", canonical)

    @property
    def offset(self) -> int:
        return (self.page - 1) * self.page_size


def like_pattern(search: str) -> str:
    """``%term%`` with the LIKE wildcards of ``term`` escaped, so a search is always a plain substring."""
    escaped = search.strip().replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def range_start(now: datetime, zone: ZoneInfo, days: int) -> datetime:
    """Local midnight of the first of the last ``days`` days (today counts as one), as an aware datetime."""
    local = now.astimezone(zone)
    first = local.replace(hour=0, minute=0, second=0, microsecond=0) - timedelta(days=days - 1)
    return first


def range_days(now: datetime, zone: ZoneInfo, days: int) -> list[date]:
    first = range_start(now, zone, days).date()
    return [first + timedelta(days=i) for i in range(days)]


def _usage_range(f: UsageFilter, now: datetime, zone: ZoneInfo, alias: str = "u") -> tuple[str, dict[str, Any]]:
    where = f"{alias}.at >= :since AND {alias}.at <= :now"
    params: dict[str, Any] = {"since": range_start(now, zone, f.days), "now": now}
    if f.user_id is not None:
        where += f" AND {alias}.user_id = CAST(:user_id AS uuid)"
        params["user_id"] = f.user_id
    return where, params


def _users_cte(f: UsageFilter, now: datetime, zone: ZoneInfo, *, widen_to_range: bool = False) -> Query:
    """``WITH ... filtered`` of every user matching the filter, numbered in the requested order (column ``rn``).

    A user is an identity, a user with an override, or a user with usage since the start of the oldest window. The
    export (``widen_to_range``) also takes the users with usage anywhere in its range, known or not.
    """
    starts = window_starts(now, zone)
    floor = min(starts.values())
    if widen_to_range:
        floor = min(floor, range_start(now, zone, f.days))
    params: dict[str, Any] = {
        "now": now,
        "floor": floor,
        "start_5h": starts["5h"],
        "start_week": starts["week"],
        "start_month": starts["month"],
    }
    where = []
    if f.user_id is not None:
        where.append("b.user_id = CAST(:f_user_id AS uuid)")
        params["f_user_id"] = f.user_id
    if f.search.strip():
        where.append("(b.email ILIKE :pat OR b.name ILIKE :pat OR b.user_id::text ILIKE :pat)")
        params["pat"] = like_pattern(f.search)
    direction = "DESC" if f.order == "desc" else "ASC"
    order_by = f"{_SORT_SQL[f.sort]} {direction} NULLS LAST, b.user_id"
    sql = (
        "WITH win AS ("
        "SELECT u.user_id, "
        "COALESCE(sum(u.weighted_tokens) FILTER (WHERE u.at >= :start_5h), 0) AS used_5h, "
        "COALESCE(sum(u.weighted_tokens) FILTER (WHERE u.at >= :start_week), 0) AS used_week, "
        "COALESCE(sum(u.weighted_tokens) FILTER (WHERE u.at >= :start_month), 0) AS used_month "
        'FROM "pleiades"."usage" u WHERE u.at >= :floor AND u.at <= :now GROUP BY u.user_id), '
        'ids AS (SELECT user_id FROM "pleiades"."identities" UNION SELECT user_id FROM win '
        'UNION SELECT user_id FROM "pleiades"."quota_overrides"), '
        "base AS (SELECT ids.user_id, i.email, i.name, i.first_seen_at, i.last_seen_at, "
        "COALESCE(w.used_5h, 0) AS used_5h, COALESCE(w.used_week, 0) AS used_week, "
        "COALESCE(w.used_month, 0) AS used_month, o.user_id IS NOT NULL AS has_override, "
        "o.limit_5h, o.limit_week, o.limit_month "
        'FROM ids LEFT JOIN "pleiades"."identities" i ON i.user_id = ids.user_id '
        "LEFT JOIN win w ON w.user_id = ids.user_id "
        'LEFT JOIN "pleiades"."quota_overrides" o ON o.user_id = ids.user_id), '
        "filtered AS (SELECT b.*, row_number() OVER (ORDER BY " + order_by + ") AS rn FROM base b"
        + (" WHERE " + " AND ".join(where) if where else "")
        + ")"
    )
    return Query(sql, params)


def build_list_query(f: UsageFilter, now: datetime, zone: ZoneInfo) -> Query:
    """One page of users with the used weighted tokens of the three windows, and the total of matching users.

    Every statement returns at least one row: ``total`` is set on it, and the user columns are null when the page is
    empty. One query, however many users the page has.
    """
    cte = _users_cte(f, now, zone)
    params = {**cte.params, "offset": f.offset, "end": f.offset + f.page_size}
    sql = (
        cte.sql + " SELECT t.n AS total, p.user_id::text AS user_id, p.email, p.name, p.first_seen_at, p.last_seen_at, "
        "p.used_5h, p.used_week, p.used_month, p.has_override, p.limit_5h, p.limit_week, p.limit_month "
        "FROM (SELECT count(*) AS n FROM filtered) t "
        "LEFT JOIN (SELECT * FROM filtered WHERE rn > :offset AND rn <= :end) p ON true ORDER BY p.rn"
    )
    return Query(sql, params)


def build_series_query(f: UsageFilter, now: datetime, zone: ZoneInfo) -> Query:
    """Usage per local day, for the range and the optional user."""
    where, params = _usage_range(f, now, zone)
    params["tz"] = str(zone)
    sql = (
        "SELECT (u.at AT TIME ZONE :tz)::date AS day, count(*) AS requests, "
        "COALESCE(sum(u.input_tokens), 0) AS input_tokens, COALESCE(sum(u.output_tokens), 0) AS output_tokens, "
        "COALESCE(sum(u.weighted_tokens), 0) AS weighted_tokens, count(DISTINCT u.user_id) AS active_users "
        f'FROM "pleiades"."usage" u WHERE {where} GROUP BY 1 ORDER BY 1'
    )
    return Query(sql, params)


def build_by_model_query(f: UsageFilter, now: datetime, zone: ZoneInfo) -> Query:
    where, params = _usage_range(f, now, zone)
    sql = (
        "SELECT u.model, count(*) AS requests, COALESCE(sum(u.input_tokens), 0) AS input_tokens, "
        "COALESCE(sum(u.output_tokens), 0) AS output_tokens, COALESCE(sum(u.weighted_tokens), 0) AS weighted_tokens "
        f'FROM "pleiades"."usage" u WHERE {where} GROUP BY u.model ORDER BY weighted_tokens DESC, u.model'
    )
    return Query(sql, params)


def build_top_query(f: UsageFilter, now: datetime, zone: ZoneInfo, limit: int = DEFAULT_TOP) -> Query:
    where, params = _usage_range(f, now, zone)
    params["limit"] = max(1, min(int(limit), MAX_TOP))
    sql = (
        "SELECT u.user_id::text AS user_id, i.email, i.name, count(*) AS requests, "
        "COALESCE(sum(u.input_tokens), 0) AS input_tokens, COALESCE(sum(u.output_tokens), 0) AS output_tokens, "
        "COALESCE(sum(u.weighted_tokens), 0) AS weighted_tokens "
        'FROM "pleiades"."usage" u LEFT JOIN "pleiades"."identities" i ON i.user_id = u.user_id '
        f"WHERE {where} GROUP BY u.user_id, i.email, i.name ORDER BY weighted_tokens DESC, u.user_id LIMIT :limit"
    )
    return Query(sql, params)


def build_summary_query(f: UsageFilter, now: datetime, zone: ZoneInfo) -> Query:
    where, params = _usage_range(f, now, zone)
    sql = (
        "SELECT count(*) AS requests, COALESCE(sum(u.input_tokens), 0) AS input_tokens, "
        "COALESCE(sum(u.output_tokens), 0) AS output_tokens, COALESCE(sum(u.weighted_tokens), 0) AS weighted_tokens, "
        f'count(DISTINCT u.user_id) AS active_users FROM "pleiades"."usage" u WHERE {where}'
    )
    return Query(sql, params)


def build_export_query(f: UsageFilter, now: datetime, zone: ZoneInfo) -> Query:
    """One row per user, day and model for the users of ``f`` (all pages, in the order of the list), at most 100000."""
    cte = _users_cte(f, now, zone, widen_to_range=True)
    params = {**cte.params, "since": range_start(now, zone, f.days), "tz": str(zone), "max_rows": MAX_EXPORT_ROWS}
    sql = (
        cte.sql + " SELECT x.user_id::text AS user_id, x.email, x.day, x.model, x.requests, x.input_tokens, "
        "x.output_tokens, x.weighted_tokens FROM (SELECT f.rn, f.user_id, f.email, (u.at AT TIME ZONE :tz)::date AS day, "
        "u.model, count(*) AS requests, COALESCE(sum(u.input_tokens), 0) AS input_tokens, "
        "COALESCE(sum(u.output_tokens), 0) AS output_tokens, COALESCE(sum(u.weighted_tokens), 0) AS weighted_tokens "
        'FROM filtered f JOIN "pleiades"."usage" u ON u.user_id = f.user_id AND u.at >= :since AND u.at <= :now '
        "GROUP BY f.rn, f.user_id, f.email, 4, u.model) x ORDER BY x.rn, x.day, x.model LIMIT :max_rows"
    )
    return Query(sql, params)


def fill_series(rows: Iterable[Mapping[str, Any]], days: list[date]) -> list[dict[str, Any]]:
    """One entry per day of the range, with zeros for the days that have no usage."""
    by_day = {row["day"]: row for row in rows}
    out = []
    for day in days:
        row = by_day.get(day)
        out.append(
            {
                "day": day.isoformat(),
                "requests": int(row["requests"]) if row else 0,
                "input_tokens": int(row["input_tokens"]) if row else 0,
                "output_tokens": int(row["output_tokens"]) if row else 0,
                "weighted_tokens": float(row["weighted_tokens"]) if row else 0.0,
                "active_users": int(row["active_users"]) if row else 0,
            }
        )
    return out


def csv_escape(cell: Optional[str]) -> str:
    """One CSV cell. Text that a spreadsheet would read as a formula gets a leading apostrophe; a cell with a comma,
    a quote or a line break is quoted, with the quotes doubled."""
    text = "" if cell is None else str(cell)
    if text.startswith(FORMULA_PREFIXES):
        text = "'" + text
    if any(ch in text for ch in (",", '"', "\n", "\r")):
        text = '"' + text.replace('"', '""') + '"'
    return text


def _number(value: Any) -> str:
    number = float(value)
    return str(int(number)) if number == int(number) else repr(number)


def build_export_rows(rows: Iterable[Mapping[str, Any]]) -> list[str]:
    """The CSV lines (header first, each ending in CRLF) for the rows of ``build_export_query``."""
    lines = [",".join(EXPORT_COLUMNS) + "\r\n"]
    for row in rows:
        day = row["day"]
        cells = [
            csv_escape(row["user_id"]),
            csv_escape(row.get("email")),
            csv_escape(day.isoformat() if isinstance(day, date) else str(day)),
            csv_escape(row["model"]),
            _number(row["requests"]),
            _number(row["input_tokens"]),
            _number(row["output_tokens"]),
            _number(row["weighted_tokens"]),
        ]
        lines.append(",".join(cells) + "\r\n")
    return lines
