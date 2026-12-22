"""Migration 0012 against a real PostgreSQL (a throwaway database): applies, reverts, changes no row."""
from __future__ import annotations

import pytest

pytest.importorskip("sqlalchemy")
from alembic import command  # noqa: E402
from sqlalchemy import create_engine, text  # noqa: E402

from server.database import alembic_config, sqlalchemy_url, upgrade  # noqa: E402

NEW_TABLES = ("identities", "quota_reservations")
USER_ID_TABLES = ("usage", "quota_overrides", "jobs", "auto_decisions", "model_requests")
OWNER_USER_ID_TABLES = ("workers", "registration_codes")
SNAPSHOT_TABLES = ("usage", "quota_overrides", "workers", "registration_codes")


def _snapshot(conn) -> dict:
    return {
        t: sorted(
            str(r[0]) for r in conn.execute(text(f'SELECT to_jsonb(x)::text FROM "pleiades"."{t}" x'))
        )
        for t in SNAPSHOT_TABLES
    }


def _columns(conn, table: str) -> set:
    rows = conn.execute(
        text("SELECT column_name FROM information_schema.columns WHERE table_schema = 'pleiades' AND table_name = :t"),
        {"t": table},
    )
    return {r[0] for r in rows}


def _tables(conn) -> set:
    rows = conn.execute(text("SELECT table_name FROM information_schema.tables WHERE table_schema = 'pleiades'"))
    return {r[0] for r in rows}


def test_0012_applies_and_reverts_without_changing_rows(database_url):
    upgrade(database_url, "0011")
    engine = create_engine(sqlalchemy_url(database_url))
    with engine.begin() as conn:
        conn.execute(
            text(
                'INSERT INTO "pleiades"."usage" (email, model, requested_model, input_tokens, output_tokens, '
                "weight, weighted_tokens) VALUES ('ana-label', 'm', 'm', 10, 20, 1.5, 45)"
            )
        )
        conn.execute(text('INSERT INTO "pleiades"."quota_overrides" (email, limit_5h) VALUES (\'ana-label\', 7)'))
        conn.execute(
            text('INSERT INTO "pleiades"."workers" (id, name, owner_email) VALUES (\'w1\', \'w\', \'ana-label\')')
        )
        conn.execute(
            text(
                'INSERT INTO "pleiades"."registration_codes" (code_hash, created_by, owner_email, expires_at) '
                "VALUES ('h', 'admin', 'ana-label', now() + interval '1 day')"
            )
        )
        before = _snapshot(conn)
        tables_before = _tables(conn)
    with engine.begin() as conn:
        assert not set(NEW_TABLES) & tables_before

    upgrade(database_url, "0012")
    with engine.connect() as conn:
        assert set(NEW_TABLES) <= _tables(conn)
        for table in USER_ID_TABLES:
            assert "user_id" in _columns(conn, table)
        for table in OWNER_USER_ID_TABLES:
            assert "owner_user_id" in _columns(conn, table)
        assert "partial" in _columns(conn, "usage")
        after = _snapshot(conn)
    # Old columns keep their values; the new columns are NULL (partial is false).
    for table, rows in before.items():
        assert len(after[table]) == len(rows)
    with engine.connect() as conn:
        row = conn.execute(text('SELECT user_id, partial FROM "pleiades"."usage"')).one()
        assert row.user_id is None and row.partial is False
        assert conn.execute(text('SELECT owner_user_id FROM "pleiades"."workers"')).scalar_one() is None
        assert conn.execute(text('SELECT user_id FROM "pleiades"."quota_overrides"')).scalar_one() is None
        assert conn.execute(text('SELECT count(*) FROM "pleiades"."identities"')).scalar_one() == 0

    command.downgrade(alembic_config(database_url), "0011")
    with engine.connect() as conn:
        assert _tables(conn) == tables_before
        for table in USER_ID_TABLES:
            assert "user_id" not in _columns(conn, table)
        for table in OWNER_USER_ID_TABLES:
            assert "owner_user_id" not in _columns(conn, table)
        assert "partial" not in _columns(conn, "usage")
        assert _snapshot(conn) == before
    engine.dispose()
