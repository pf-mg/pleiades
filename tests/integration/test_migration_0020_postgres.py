"""Migration 0020 against a real PostgreSQL (a throwaway database) (spec distributed-inference-workers, design Data
Models).

It applies on top of 0019 and reverts to it, keeping existing usage rows. The CHECK constraints and the cascade hold.
"""
from __future__ import annotations

import pytest

pytest.importorskip("sqlalchemy")

from alembic import command  # noqa: E402
from sqlalchemy import create_engine, text  # noqa: E402
from sqlalchemy.exc import IntegrityError  # noqa: E402

from server.database import alembic_config, sqlalchemy_url, upgrade  # noqa: E402

NEW_TABLES = {"external_backends", "backend_instances", "backend_models"}
NEW_USAGE_COLUMNS = {"backend_instance_id", "audio_seconds"}


def _columns(conn, table: str) -> set:
    rows = conn.execute(
        text("SELECT column_name FROM information_schema.columns WHERE table_schema = 'pleiades' AND table_name = :t"),
        {"t": table},
    )
    return {r[0] for r in rows}


def _tables(conn) -> set:
    rows = conn.execute(text("SELECT table_name FROM information_schema.tables WHERE table_schema = 'pleiades'"))
    return {r[0] for r in rows}


def _version(conn) -> str:
    return conn.execute(text('SELECT version_num FROM "pleiades"."alembic_version"')).scalar_one()


def _refused(engine, sql: str) -> bool:
    try:
        with engine.begin() as conn:
            conn.execute(text(sql))
    except IntegrityError:
        return True
    return False


def test_0020_applies_and_reverts_keeping_usage(database_url):
    upgrade(database_url, "0019")
    engine = create_engine(sqlalchemy_url(database_url))
    with engine.connect() as conn:
        assert not NEW_TABLES & _tables(conn)
        base_columns = _columns(conn, "usage")
        assert not NEW_USAGE_COLUMNS & base_columns
    upgrade(database_url, "0020")
    with engine.connect() as conn:
        assert _version(conn) == "0020"
        assert NEW_TABLES <= _tables(conn)
        assert NEW_USAGE_COLUMNS <= _columns(conn, "usage")
    command.downgrade(alembic_config(database_url), "0019")
    with engine.connect() as conn:
        assert _version(conn) == "0019"
        assert not NEW_TABLES & _tables(conn)
        assert _columns(conn, "usage") == base_columns
    upgrade(database_url)  # applies again
    engine.dispose()


def test_checks_cascade_and_defaults_hold(database_url):
    upgrade(database_url)
    engine = create_engine(sqlalchemy_url(database_url))
    with engine.begin() as conn:
        conn.execute(text("INSERT INTO pleiades.external_backends (name, created_by) VALUES ('b1', 'admin')"))
    assert _refused(engine, "INSERT INTO pleiades.external_backends (name, created_by) VALUES ('b1', 'admin')")
    instance = (
        "INSERT INTO pleiades.backend_instances (backend_id, kind, base_url, concurrency_limit) "
        "SELECT id, '{}', 'https://backend.example.test/v1', {} FROM pleiades.external_backends WHERE name = 'b1'"
    )
    assert _refused(engine, instance.format("video", 1))
    assert _refused(engine, instance.format("chat", 0))
    for kind in ("chat", "ocr", "speech"):
        assert not _refused(engine, instance.format(kind, 2)), kind
    with engine.begin() as conn:
        assert conn.execute(text("SELECT DISTINCT state FROM pleiades.backend_instances")).all() == [("available",)]
    assert _refused(engine, "UPDATE pleiades.backend_instances SET state = 'broken'")
    with engine.begin() as conn:
        conn.execute(
            text("INSERT INTO pleiades.backend_models (instance_id, model) SELECT id, 'm' FROM pleiades.backend_instances")
        )
        assert conn.execute(text("SELECT count(*) FROM pleiades.backend_models")).scalar_one() == 3
        conn.execute(text("DELETE FROM pleiades.external_backends"))
        assert conn.execute(text("SELECT count(*) FROM pleiades.backend_instances")).scalar_one() == 0
        assert conn.execute(text("SELECT count(*) FROM pleiades.backend_models")).scalar_one() == 0
    engine.dispose()
