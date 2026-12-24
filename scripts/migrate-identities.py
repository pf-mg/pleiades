#!/usr/bin/env python3
"""One-time identity migration of the Cutover (Requirement 4): e-mail keyed rows get a ``user_id``.

Run it with the Gateway stopped, after migration ``0012`` and before migration ``0013``::

    python scripts/migrate-identities.py --identity-map identity-map.json --dry-run
    python scripts/migrate-identities.py --identity-map identity-map.json

``identity-map.json`` is the output of ``python -m open_webui.utils.rocket_identity_export`` in Rocket Web
(``{"lowercase-email": "user-id"}``). Several e-mails may point to the same User_Id: add the old e-mail of a user who
changed it before the Cutover and its rows resolve to the current User_Id (Requirement 4.8).

For each table the rows that still lack a User_Id (``user_id IS NULL``; ``owner_user_id IS NULL`` and an
``owner_email`` for ``workers`` and ``registration_codes``) are split by ``server.identity.migration.partition_rows``:

* resolved rows get the User_Id;
* an unresolved ``usage``, ``jobs`` or ``auto_decisions`` row moves to ``<table>_unresolved``, so it counts for
  no quota (the tables are created here with ``CREATE TABLE IF NOT EXISTS ... (LIKE ...)``; migration ``0013``
  creates them the same way when the tool did not);
* an unresolved ``quota_overrides`` row is printed with its limits and deleted;
* an unresolved ``model_requests`` row is printed and deleted (the owner asks for the model again);
* a worker with an unresolved owner is revoked and a registration code with an unresolved owner is expired. Both are
  printed with the owner e-mail, and the e-mail is cleared so migration ``0013`` does not count them;
* when two e-mails of ``quota_overrides`` resolve to the same User_Id, the row that already has a ``user_id`` wins,
  else the most recently updated one, and the others are printed and deleted (``0013`` makes ``user_id`` the key).

``--dry-run`` prints the count of resolved rows and the unresolved e-mails per table and changes nothing, not even
the ``_unresolved`` tables. A run changes every table in one transaction. A second run with the same map finds
no row left to change, so the database is the same (Requirement 4.11).

Exit codes: ``0`` done, ``2`` configuration error (map, database URL, schema not at revision 0012).
"""
from __future__ import annotations

import argparse
import json
import os
import sys
from collections import defaultdict
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Mapping, Optional, TextIO

REPO_ROOT = Path(__file__).resolve().parent.parent
if str(REPO_ROOT) not in sys.path:
    sys.path.insert(0, str(REPO_ROOT))

from server.identity.migration import normalize_identity_map, partition_rows  # noqa: E402

EXIT_OK = 0
EXIT_CONFIG = 2

SCHEMA = "pleiades"
MOVED_TABLES = ("usage", "jobs", "auto_decisions")
OVERRIDE_LIMIT_COLUMNS = ("limit_5h", "limit_week", "limit_month")


class ConfigError(Exception):
    """The map, the database or the schema is not usable. Nothing was changed."""


@dataclass
class TableReport:
    """What happens to the rows of one table: ``resolved`` is a count, ``unresolved`` maps raw e-mail to a row count."""

    table: str
    resolved: int = 0
    unresolved: dict[str, int] = field(default_factory=dict)
    action: str = ""
    details: list[str] = field(default_factory=list)

    @property
    def unresolved_rows(self) -> int:
        return sum(self.unresolved.values())


def load_identity_map(path: str) -> dict[str, str]:
    try:
        raw_text = sys.stdin.read() if path == "-" else Path(path).read_text(encoding="utf-8")
        raw = json.loads(raw_text)
    except (OSError, ValueError) as exc:
        raise ConfigError(f"cannot read the Identity_Map ({type(exc).__name__})") from None
    if not isinstance(raw, dict):
        raise ConfigError("the Identity_Map must be a JSON object of e-mail to User_Id")
    try:
        return normalize_identity_map(raw)
    except ValueError as exc:
        raise ConfigError(str(exc)) from None


def _t(table: str) -> str:
    return f'"{SCHEMA}"."{table}"'


def _columns(conn: Any, table: str) -> set[str]:
    from sqlalchemy import text

    rows = conn.execute(
        text("SELECT column_name FROM information_schema.columns WHERE table_schema = :s AND table_name = :t"),
        {"s": SCHEMA, "t": table},
    )
    return {r[0] for r in rows}


def check_schema(conn: Any) -> None:
    """The tool needs migration 0012 applied (``user_id`` columns) and 0013 not yet applied (e-mail columns)."""
    expected = {
        "usage": {"user_id", "email"},
        "quota_overrides": {"user_id", "email"},
        "jobs": {"user_id", "email"},
        "auto_decisions": {"user_id", "email"},
        "model_requests": {"user_id", "owner_email"},
        "workers": {"owner_user_id", "owner_email"},
        "registration_codes": {"owner_user_id", "owner_email"},
    }
    for table, wanted in expected.items():
        have = _columns(conn, table)
        if not have:
            raise ConfigError(f"table {SCHEMA}.{table} does not exist")
        missing = wanted - have
        if missing:
            raise ConfigError(
                f"{SCHEMA}.{table} lacks {', '.join(sorted(missing))}: the tool runs after migration 0012 and before 0013"
            )


def _distinct_emails(conn: Any, table: str, email_column: str, owner_column: str, owned: bool = False) -> dict[str, int]:
    """Raw e-mail to row count, for the rows of ``table`` that still lack a User_Id.

    Every such row counts, an empty e-mail included (it resolves to nobody). For ``owned`` tables (workers and codes) a
    row without an owner e-mail has no owner and needs no User_Id, the same rule migration 0013 applies.
    """
    from sqlalchemy import text

    owner_filter = f"AND {email_column} IS NOT NULL AND btrim({email_column}) <> ''" if owned else ""
    rows = conn.execute(
        text(
            f"SELECT {email_column} AS e, count(*) AS n FROM {_t(table)} "
            f"WHERE {owner_column} IS NULL {owner_filter} "
            f"GROUP BY {email_column} ORDER BY {email_column}"
        )
    )
    return {r.e: int(r.n) for r in rows}


def _partition(emails: Mapping[str, int], identity_map: Mapping[str, str]) -> tuple[dict[str, str], dict[str, int]]:
    """``(raw e-mail to User_Id, raw e-mail to count)`` for the resolved and the unresolved e-mails."""
    part = partition_rows(list(emails), identity_map, lambda email: email)
    return dict(part.resolved), {email: emails[email] for email in part.unresolved}


def _update_user_id(conn: Any, table: str, email_column: str, user_column: str, resolved: Mapping[str, str]) -> None:
    from sqlalchemy import text

    for email, user_id in resolved.items():
        conn.execute(
            text(
                f"UPDATE {_t(table)} SET {user_column} = CAST(:uid AS uuid) "
                f"WHERE {user_column} IS NULL AND {email_column} = :email"
            ),
            {"uid": user_id, "email": email},
        )


def plan_moved_table(conn: Any, table: str, identity_map: Mapping[str, str]) -> tuple[TableReport, dict[str, str]]:
    emails = _distinct_emails(conn, table, "email", "user_id")
    resolved, unresolved = _partition(emails, identity_map)
    report = TableReport(table, sum(emails[e] for e in resolved), unresolved, f"unresolved rows move to {table}_unresolved")
    return report, resolved


def apply_moved_table(conn: Any, report: TableReport, resolved: Mapping[str, str]) -> None:
    from sqlalchemy import text

    table = report.table
    _update_user_id(conn, table, "email", "user_id", resolved)
    if not report.unresolved:
        return
    moved = _t(f"{table}_unresolved")
    emails = list(report.unresolved)
    where = f"user_id IS NULL AND email = ANY(CAST(:emails AS text[]))"
    conn.execute(text(f"INSERT INTO {moved} SELECT * FROM {_t(table)} WHERE {where}"), {"emails": emails})
    if table == "jobs":
        # No prompt content is kept for a job nobody can be charged for; the payload purge does not look here.
        conn.execute(text(f"UPDATE {moved} SET payload = NULL WHERE payload IS NOT NULL"))
    conn.execute(text(f"DELETE FROM {_t(table)} WHERE {where}"), {"emails": emails})


def create_unresolved_tables(conn: Any) -> None:
    """Same statement as migration 0013 runs, so the order of the two does not matter."""
    from sqlalchemy import text

    for table in MOVED_TABLES:
        conn.execute(text(f"CREATE TABLE IF NOT EXISTS {_t(table + '_unresolved')} (LIKE {_t(table)})"))


def _fmt(value: Any) -> str:
    return "-" if value is None else str(value)


def plan_overrides(conn: Any, identity_map: Mapping[str, str]) -> tuple[TableReport, dict[str, str], list[str]]:
    """Resolve ``quota_overrides``. Returns the report, ``email -> user_id`` to set and the e-mails to delete."""
    from sqlalchemy import text

    rows = conn.execute(
        text(
            'SELECT email, user_id::text AS user_id, limit_5h, limit_week, limit_month, updated_at '
            f"FROM {_t('quota_overrides')} ORDER BY email"
        )
    ).all()
    legacy = [r for r in rows if r.user_id is None]
    report = TableReport("quota_overrides", action="unresolved rows are deleted and printed")
    part = partition_rows(legacy, identity_map, lambda r: r.email)
    # Rows that already carry a user_id (written by the new Gateway) keep it and win a conflict.
    holders: dict[str, list[Any]] = defaultdict(list)
    for r in rows:
        if r.user_id is not None:
            holders[r.user_id].append((0, r.updated_at, r.email))
    for r, uid in part.resolved:
        holders[uid].append((1, r.updated_at, r.email))
    to_set: dict[str, str] = {}
    to_delete: list[str] = []
    resolved_by_email = {r.email: uid for r, uid in part.resolved}
    for uid, candidates in holders.items():
        if len(candidates) == 1:
            if candidates[0][2] in resolved_by_email:
                to_set[candidates[0][2]] = uid
            continue
        # The row that already has a user_id wins; among legacy rows the latest update does.
        ranked = sorted(candidates, key=lambda c: (c[0] == 0, c[1]), reverse=True)
        keep, losers = ranked[0], ranked[1:]
        if keep[2] in resolved_by_email:
            to_set[keep[2]] = uid
        for _, _, email in losers:
            to_delete.append(email)
            report.details.append(f"duplicate override of the same user, deleted: {email} ({_limits(rows, email)})")
    report.resolved = len(to_set)
    for r in part.unresolved:
        report.unresolved[r.email] = report.unresolved.get(r.email, 0) + 1
        report.details.append(f"unresolved override, deleted: {r.email} ({_limits(rows, r.email)})")
        to_delete.append(r.email)
    return report, to_set, to_delete


def _limits(rows: list[Any], email: str) -> str:
    row = next(r for r in rows if r.email == email)
    return ", ".join(f"{c}={_fmt(getattr(row, c))}" for c in OVERRIDE_LIMIT_COLUMNS)


def apply_overrides(conn: Any, to_set: Mapping[str, str], to_delete: list[str]) -> None:
    from sqlalchemy import text

    if to_delete:
        conn.execute(
            # ``email`` is still the primary key, so this deletes exactly the rows named in the report.
            text(f"DELETE FROM {_t('quota_overrides')} WHERE email = ANY(CAST(:emails AS text[]))"),
            {"emails": to_delete},
        )
    _update_user_id(conn, "quota_overrides", "email", "user_id", to_set)


def plan_owned_table(conn: Any, table: str, identity_map: Mapping[str, str]) -> tuple[TableReport, dict[str, str]]:
    """``workers`` and ``registration_codes``: rows with an owner e-mail and no ``owner_user_id``."""
    emails = _distinct_emails(conn, table, "owner_email", "owner_user_id", owned=True)
    resolved, unresolved = _partition(emails, identity_map)
    action = "workers with an unresolved owner are revoked" if table == "workers" else (
        "registration codes with an unresolved owner are expired"
    )
    return TableReport(table, sum(emails[e] for e in resolved), unresolved, action), resolved


def describe_unresolved_owners(conn: Any, table: str, emails: list[str]) -> list[str]:
    from sqlalchemy import text

    if not emails:
        return []
    if table == "workers":
        rows = conn.execute(
            text(
                f"SELECT name, owner_email FROM {_t('workers')} "
                "WHERE owner_user_id IS NULL AND owner_email = ANY(CAST(:emails AS text[])) ORDER BY name"
            ),
            {"emails": emails},
        )
        return [f"worker revoked, the owner registers it again: {r.name} (owner {r.owner_email})" for r in rows]
    rows = conn.execute(
        text(
            f"SELECT owner_email, created_at, used_at FROM {_t('registration_codes')} "
            "WHERE owner_user_id IS NULL AND owner_email = ANY(CAST(:emails AS text[])) ORDER BY created_at"
        ),
        {"emails": emails},
    )
    return [
        f"registration code expired (created {r.created_at:%Y-%m-%d}, {'used' if r.used_at else 'unused'}): owner {r.owner_email}"
        for r in rows
    ]


def apply_owned_table(conn: Any, report: TableReport, resolved: Mapping[str, str]) -> None:
    from sqlalchemy import text

    table = report.table
    _update_user_id(conn, table, "owner_email", "owner_user_id", resolved)
    if not report.unresolved:
        return
    params = {"emails": list(report.unresolved)}
    where = "owner_user_id IS NULL AND owner_email = ANY(CAST(:emails AS text[]))"
    if table == "workers":
        # The same as ``WorkerRegistry.unregister``: no token, no announced models, no allocation.
        revoked = [
            r.id
            for r in conn.execute(
                text(
                    f"UPDATE {_t(table)} SET state = 'revoked', token_hash = NULL, owner_email = NULL "
                    f"WHERE {where} RETURNING id"
                ),
                params,
            )
        ]
        for dependent in ("worker_models", "worker_allocations"):
            conn.execute(text(f"DELETE FROM {_t(dependent)} WHERE worker_id = ANY(CAST(:ids AS text[]))"), {"ids": revoked})
    else:
        conn.execute(
            text(f"UPDATE {_t(table)} SET expires_at = LEAST(expires_at, now()), owner_email = NULL WHERE {where}"),
            params,
        )


def plan_model_requests(conn: Any, identity_map: Mapping[str, str]) -> tuple[TableReport, dict[str, str]]:
    emails = _distinct_emails(conn, "model_requests", "owner_email", "user_id")
    resolved, unresolved = _partition(emails, identity_map)
    return TableReport("model_requests", sum(emails[e] for e in resolved), unresolved, "unresolved rows are deleted"), resolved


def apply_model_requests(conn: Any, report: TableReport, resolved: Mapping[str, str]) -> None:
    from sqlalchemy import text

    _update_user_id(conn, "model_requests", "owner_email", "user_id", resolved)
    if report.unresolved:
        conn.execute(
            text(
                f"DELETE FROM {_t('model_requests')} WHERE user_id IS NULL AND owner_email = ANY(CAST(:emails AS text[]))"
            ),
            {"emails": list(report.unresolved)},
        )


def migrate(conn: Any, identity_map: Mapping[str, str], dry_run: bool) -> list[TableReport]:
    """Plan every table, then (unless ``dry_run``) apply it. ``conn`` is one open transaction."""
    check_schema(conn)
    reports: list[TableReport] = []
    steps: list[Any] = []
    for table in MOVED_TABLES[:1]:
        report, resolved = plan_moved_table(conn, table, identity_map)
        reports.append(report)
        steps.append(lambda r=report, m=resolved: apply_moved_table(conn, r, m))
    report, to_set, to_delete = plan_overrides(conn, identity_map)
    reports.append(report)
    steps.append(lambda: apply_overrides(conn, to_set, to_delete))
    for table in MOVED_TABLES[1:]:
        report, resolved = plan_moved_table(conn, table, identity_map)
        reports.append(report)
        steps.append(lambda r=report, m=resolved: apply_moved_table(conn, r, m))
    report, resolved = plan_model_requests(conn, identity_map)
    reports.append(report)
    steps.append(lambda r=report, m=resolved: apply_model_requests(conn, r, m))
    for table in ("workers", "registration_codes"):
        report, resolved = plan_owned_table(conn, table, identity_map)
        report.details.extend(describe_unresolved_owners(conn, table, list(report.unresolved)))
        reports.append(report)
        steps.append(lambda r=report, m=resolved: apply_owned_table(conn, r, m))
    if not dry_run:
        create_unresolved_tables(conn)
        for step in steps:
            step()
    return reports


def print_report(reports: list[TableReport], dry_run: bool, out: TextIO) -> None:
    print("DRY RUN: nothing was changed" if dry_run else "Migration applied", file=out)
    for r in reports:
        print(f"{r.table}: resolved {r.resolved} rows, unresolved {r.unresolved_rows} rows", file=out)
        if r.unresolved:
            print(f"  {r.action}", file=out)
            for email, count in r.unresolved.items():
                print(f"  unresolved e-mail: {email} ({count} rows)", file=out)
        for line in r.details:
            print(f"  {line}", file=out)


def run(database_url: str, identity_map: Mapping[str, str], dry_run: bool, out: TextIO) -> list[TableReport]:
    from sqlalchemy import create_engine

    from server.database import sqlalchemy_url

    engine = create_engine(sqlalchemy_url(database_url))
    try:
        with engine.begin() as conn:
            reports = migrate(conn, identity_map, dry_run)
    finally:
        engine.dispose()
    print_report(reports, dry_run, out)
    return reports


def main(argv: Optional[list[str]] = None, out: TextIO = sys.stdout) -> int:
    parser = argparse.ArgumentParser(description="Set the User_Id of the e-mail keyed rows of the Gateway database.")
    parser.add_argument("--identity-map", required=True, help="JSON file {e-mail: User_Id} from Rocket Web, or - for stdin")
    parser.add_argument("--database-url", default=None, help="PostgreSQL URL (default: the DATABASE_URL variable)")
    parser.add_argument("--dry-run", action="store_true", help="print the counts and the unresolved e-mails, change nothing")
    args = parser.parse_args(argv)
    try:
        url = args.database_url or os.environ.get("DATABASE_URL")
        if not url:
            raise ConfigError("DATABASE_URL is not set and --database-url was not given")
        identity_map = load_identity_map(args.identity_map)
        run(url, identity_map, args.dry_run, out)
    except ConfigError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return EXIT_CONFIG
    except Exception as exc:  # database unreachable, bad URL: no URL or password in the message
        print(f"error: the database step failed ({type(exc).__name__})", file=sys.stderr)
        return EXIT_CONFIG
    return EXIT_OK


if __name__ == "__main__":
    sys.exit(main())
