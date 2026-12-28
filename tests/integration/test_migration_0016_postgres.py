"""Migration 0016 against a real PostgreSQL (a throwaway database): the ``jobs`` indexes of the Cluster page
(spec worker-model-push-and-panel, Requirements 15.5, 15.6). It creates indexes only and reverts without touching a row.
"""
from __future__ import annotations

import pytest

pytest.importorskip("sqlalchemy")
from alembic import command  # noqa: E402
from sqlalchemy import create_engine, text  # noqa: E402

from server.database import alembic_config, sqlalchemy_url, upgrade  # noqa: E402

NEW_INDEXES = {"jobs_finished_at_idx", "jobs_created_at_idx", "jobs_active_state_idx"}


def _indexes(conn, table: str) -> set:
    rows = conn.execute(text("SELECT indexname FROM pg_indexes WHERE schemaname = 'pleiades' AND tablename = :t"), {"t": table})
    return {r[0] for r in rows}


def test_0016_adds_indexes_without_changing_a_row_and_reverts(database_url):
    upgrade(database_url, "0015")
    engine = create_engine(sqlalchemy_url(database_url))
    with engine.begin() as conn:
        conn.execute(text("INSERT INTO pleiades.jobs (id, user_id, model, state) "
                "VALUES ('j1', '00000000-0000-4000-8000-00000000000a', 'm', 'queued')"))
        before = conn.execute(text("SELECT id, model, state FROM pleiades.jobs")).all()
        assert not NEW_INDEXES & _indexes(conn, "jobs")
        assert "usage_at_idx" in _indexes(conn, "usage")  # the usage index of Requirement 15.6 already exists
    upgrade(database_url, "0016")
    with engine.connect() as conn:
        assert conn.execute(text('SELECT version_num FROM "pleiades"."alembic_version"')).scalar_one() == "0016"
        assert NEW_INDEXES <= _indexes(conn, "jobs")
        assert conn.execute(text("SELECT id, model, state FROM pleiades.jobs")).all() == before
    command.downgrade(alembic_config(database_url), "0015")
    with engine.connect() as conn:
        assert not NEW_INDEXES & _indexes(conn, "jobs")
        assert conn.execute(text("SELECT id, model, state FROM pleiades.jobs")).all() == before
    upgrade(database_url)  # applies again
    engine.dispose()
