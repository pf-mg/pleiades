"""Migration 0021 and the ``model_artifacts`` store against a real PostgreSQL (a throwaway database) (spec
distributed-inference-workers, task 15.7).
It applies on top of 0020 and reverts to it, and ``PostgresArtifactStore`` keeps one row per model reference.
"""
from __future__ import annotations
import asyncio
import pytest
pytest.importorskip("sqlalchemy")
from alembic import command  # noqa: E402
from sqlalchemy import create_engine, text  # noqa: E402
from server.database import alembic_config, sqlalchemy_url, upgrade  # noqa: E402
from server.workers.hf_artifacts import HfArtifact, PostgresArtifactStore  # noqa: E402
REFERENCE = "hf.co/acme/tiny-gguf:Q4_K_M"
FIRST = HfArtifact("acme", "tiny-gguf", "a" * 40, "tiny-Q4_K_M.gguf", "1" * 64, 5_000_000_000)
SECOND = HfArtifact("acme", "tiny-gguf", "b" * 40, "tiny-Q4_K_M.gguf", "2" * 64, 6_000_000_000)
def _tables(conn) -> set:
    rows = conn.execute(text("SELECT table_name FROM information_schema.tables WHERE table_schema = 'pleiades'"))
    return {r[0] for r in rows}
def _version(conn) -> str:
    return conn.execute(text('SELECT version_num FROM "pleiades"."alembic_version"')).scalar_one()
def test_0021_applies_and_reverts(database_url):
    upgrade(database_url, "0020")
    engine = create_engine(sqlalchemy_url(database_url))
    with engine.connect() as conn:
        assert "model_artifacts" not in _tables(conn)
    upgrade(database_url, "0021")
    with engine.connect() as conn:
        assert _version(conn) == "0021" and "model_artifacts" in _tables(conn)
    command.downgrade(alembic_config(database_url), "0020")
    with engine.connect() as conn:
        assert _version(conn) == "0020" and "model_artifacts" not in _tables(conn)
    upgrade(database_url)  # applies again
    engine.dispose()
def test_the_store_keeps_one_row_per_model_and_the_latest_approval(database_url):
    upgrade(database_url)
    store = PostgresArtifactStore(database_url)
    assert asyncio.run(store.get(REFERENCE)) is None
    asyncio.run(store.put(REFERENCE, FIRST, "admin"))
    assert asyncio.run(store.get(REFERENCE)) == FIRST
    asyncio.run(store.put(REFERENCE, SECOND, "admin"))
    assert asyncio.run(store.get(REFERENCE)) == SECOND  # the latest approval replaces the first
    engine = create_engine(sqlalchemy_url(database_url))
    with engine.connect() as conn:
        assert conn.execute(text('SELECT count(*) FROM "pleiades"."model_artifacts"')).scalar_one() == 1
        assert conn.execute(text('SELECT approved_by FROM "pleiades"."model_artifacts"')).scalar_one() == "admin"
    engine.dispose()
