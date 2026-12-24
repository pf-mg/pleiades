"""Migration 0013 against a real PostgreSQL (a throwaway database) (Requirements 4.9 and 4.10).

With a row still lacking a User_Id the migration fails, names the count per table and changes nothing. Without one it
ends in the documented shape: ``user_id`` NOT NULL with a canonical UUID CHECK, ``quota_overrides`` keyed by
``user_id``, ``usage (user_id, at)`` and ``usage (at)``, no ``lower(email)`` index and no ``owner_email`` column.
"""
from __future__ import annotations

import pytest

pytest.importorskip("sqlalchemy")

from sqlalchemy import create_engine, text  # noqa: E402
from sqlalchemy.exc import IntegrityError  # noqa: E402

from server.database import sqlalchemy_url, upgrade  # noqa: E402

ANA = "0a0a0a0a-0000-4000-8000-0000000000aa"
USER_ID_TABLES = ("usage", "quota_overrides", "jobs", "auto_decisions", "model_requests")


def _version(conn) -> str:
    return conn.execute(text('SELECT version_num FROM "pleiades"."alembic_version"')).scalar_one()


def _columns(conn, table: str) -> dict[str, str]:
    rows = conn.execute(
        text(
            "SELECT column_name, is_nullable FROM information_schema.columns "
            "WHERE table_schema = 'pleiades' AND table_name = :t"
        ),
        {"t": table},
    )
    return {r[0]: r[1] for r in rows}


def _indexes(conn) -> dict[str, str]:
    rows = conn.execute(text("SELECT indexname, indexdef FROM pg_indexes WHERE schemaname = 'pleiades'"))
    return {r[0]: r[1] for r in rows}


def _seed(conn) -> None:
    """One row per table that needs a User_Id, none with it set."""
    conn.execute(
        text(
            "INSERT INTO pleiades.usage (email, model, requested_model, input_tokens, output_tokens, weight, weighted_tokens) "
            "VALUES ('a', 'm', 'm', 1, 1, 1, 2), ('b', 'm', 'm', 1, 1, 1, 2)"
        )
    )
    conn.execute(text("INSERT INTO pleiades.quota_overrides (email, limit_5h) VALUES ('a', 1)"))
    conn.execute(text("INSERT INTO pleiades.jobs (id, email, model) VALUES ('j1', 'a', 'm')"))
    conn.execute(text("INSERT INTO pleiades.auto_decisions (email, tier, model) VALUES ('a', 1, 'm')"))
    conn.execute(text("INSERT INTO pleiades.models (model, state, updated_by) VALUES ('m', 'available', 't')"))
    conn.execute(
        text(
            "INSERT INTO pleiades.workers (id, name, owner_email) VALUES ('w-owned', 'o', 'a'), "
            "('w-farm', 'f', NULL), ('w-blank', 'b', ' ')"
        )
    )
    conn.execute(text("INSERT INTO pleiades.model_requests (model, worker_id, owner_email) VALUES ('m', 'w-owned', 'a')"))
    conn.execute(
        text(
            "INSERT INTO pleiades.registration_codes (code_hash, created_by, owner_email, expires_at) "
            "VALUES ('c1', 'admin', 'a', now()), ('c2', 'admin', NULL, now())"
        )
    )


def _resolve_all(conn) -> None:
    for table in USER_ID_TABLES:
        conn.execute(text(f"UPDATE pleiades.{table} SET user_id = CAST(:u AS uuid)"), {"u": ANA})
    conn.execute(text("DELETE FROM pleiades.usage WHERE email = 'b'"))
    for table in ("workers", "registration_codes"):
        conn.execute(
            text(f"UPDATE pleiades.{table} SET owner_user_id = CAST(:u AS uuid) WHERE owner_email = 'a'"), {"u": ANA}
        )


def test_0013_fails_with_the_count_of_rows_without_user_id_and_changes_nothing(database_url):
    upgrade(database_url, "0012")
    engine = create_engine(sqlalchemy_url(database_url))
    with engine.begin() as conn:
        _seed(conn)
        columns_before = {t: _columns(conn, t) for t in USER_ID_TABLES + ("workers",)}
    with pytest.raises(Exception) as raised:
        upgrade(database_url, "0013")
    message = str(raised.value)
    # Workers and codes without an owner e-mail (NULL or blank) need no User_Id and are not counted.
    assert "8 rows still have no User_Id" in message
    for part in ("usage 2", "quota_overrides 1", "jobs 1", "auto_decisions 1", "model_requests 1", "workers 1",
                 "registration_codes 1"):  # fmt: skip
        assert part in message
    with engine.connect() as conn:
        assert _version(conn) == "0012"
        assert {t: _columns(conn, t) for t in columns_before} == columns_before
        assert "usage_unresolved" not in {r[0] for r in conn.execute(text(
            "SELECT table_name FROM information_schema.tables WHERE table_schema = 'pleiades'"))}  # fmt: skip
    engine.dispose()


def test_0013_ends_in_the_documented_shape_when_every_row_has_a_user_id(database_url):
    upgrade(database_url, "0012")
    engine = create_engine(sqlalchemy_url(database_url))
    with engine.begin() as conn:
        _seed(conn)
        _resolve_all(conn)
    upgrade(database_url, "0013")
    with engine.connect() as conn:
        assert _version(conn) == "0013"
        for table in USER_ID_TABLES:
            assert _columns(conn, table)["user_id"] == "NO", table
        for table in ("workers", "registration_codes", "model_requests"):
            assert "owner_email" not in _columns(conn, table), table
        assert "email" not in _columns(conn, "quota_overrides")
        assert "email" not in _columns(conn, "auto_decisions")
        assert {"email", "user_id"} <= set(_columns(conn, "usage")) and "email" in _columns(conn, "jobs")
        pk = conn.execute(
            text(
                "SELECT a.attname FROM pg_index i JOIN pg_attribute a ON a.attrelid = i.indrelid AND a.attnum = ANY(i.indkey) "
                "WHERE i.indrelid = 'pleiades.quota_overrides'::regclass AND i.indisprimary"
            )
        ).all()
        assert [r[0] for r in pk] == ["user_id"]
        indexes = _indexes(conn)
        assert "(user_id, at)" in indexes["usage_user_at_idx"] and indexes["usage_at_idx"].endswith("(at)")
        assert not [name for name, ddl in indexes.items() if "lower(" in ddl and "email" in ddl]
        checks = {
            r[0]
            for r in conn.execute(
                text("SELECT conname FROM pg_constraint WHERE connamespace = 'pleiades'::regnamespace AND contype = 'c'")
            )
        }
        for table in USER_ID_TABLES:
            assert f"{table}_user_id_canonical_chk" in checks
        for table in ("workers", "registration_codes"):
            assert f"{table}_owner_user_id_canonical_chk" in checks
        tables = {r[0] for r in conn.execute(text(
            "SELECT table_name FROM information_schema.tables WHERE table_schema = 'pleiades'"))}  # fmt: skip
        assert {"usage_unresolved", "jobs_unresolved", "auto_decisions_unresolved"} <= tables
        # The rows came through, and the shared worker still has no owner.
        assert conn.execute(text("SELECT count(*) FROM pleiades.usage")).scalar_one() == 1
        owners = dict(conn.execute(text("SELECT id, owner_user_id::text FROM pleiades.workers")).all())
        assert owners == {"w-owned": ANA, "w-farm": None, "w-blank": None}
    with pytest.raises(IntegrityError):
        with engine.begin() as conn:
            conn.execute(text("INSERT INTO pleiades.quota_overrides (user_id, limit_5h) VALUES (CAST(:u AS uuid), 2)"), {"u": ANA})
    with pytest.raises(IntegrityError):
        with engine.begin() as conn:
            conn.execute(text("INSERT INTO pleiades.jobs (id, model) VALUES ('j2', 'm')"))
    # Applying head again is a no-op.
    upgrade(database_url)
    engine.dispose()
