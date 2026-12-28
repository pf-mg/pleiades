"""Migration 0015 against a real PostgreSQL (a throwaway database): the progress and interruption times of
``model_operations`` (spec worker-model-push-and-panel, Requirements 4.5-4.10). It adds two nullable columns and
reverts without touching a row.
"""
from __future__ import annotations

import pytest

pytest.importorskip("sqlalchemy")

from alembic import command  # noqa: E402
from sqlalchemy import create_engine, text  # noqa: E402

from server.database import alembic_config, sqlalchemy_url, upgrade  # noqa: E402

NEW_COLUMNS = {"progress_at", "interrupted_at"}


def _columns(conn) -> dict:
    rows = conn.execute(
        text(
            "SELECT column_name, is_nullable FROM information_schema.columns "
            "WHERE table_schema = 'pleiades' AND table_name = 'model_operations'"
        )
    )
    return {r[0]: r[1] for r in rows}


def test_0015_applies_and_reverts_without_changing_a_row(database_url):
    upgrade(database_url, "0014")
    engine = create_engine(sqlalchemy_url(database_url))
    with engine.begin() as conn:
        conn.execute(text("INSERT INTO pleiades.workers (id, name) VALUES ('w1', 'one')"))
        conn.execute(
            text(
                "INSERT INTO pleiades.model_operations (worker_id, kind, model, requested_by, state) "
                "VALUES ('w1', 'push', 'a:1', 'admin', 'requested')"
            )
        )
        before = conn.execute(text("SELECT id, worker_id, model, state FROM pleiades.model_operations")).all()
        assert not NEW_COLUMNS & set(_columns(conn))
    upgrade(database_url, "0015")
    with engine.connect() as conn:
        assert conn.execute(text('SELECT version_num FROM "pleiades"."alembic_version"')).scalar_one() == "0015"
        columns = _columns(conn)
        assert NEW_COLUMNS <= set(columns) and {columns[c] for c in NEW_COLUMNS} == {"YES"}
        assert conn.execute(text("SELECT id, worker_id, model, state FROM pleiades.model_operations")).all() == before
        assert conn.execute(text("SELECT progress_at, interrupted_at FROM pleiades.model_operations")).one() == (None, None)
    command.downgrade(alembic_config(database_url), "0014")
    with engine.connect() as conn:
        assert not NEW_COLUMNS & set(_columns(conn))
        assert conn.execute(text("SELECT id, worker_id, model, state FROM pleiades.model_operations")).all() == before
    upgrade(database_url)  # applies again
    engine.dispose()
