"""Migration 0022 and the model profile with a llama.cpp build against a real PostgreSQL (a throwaway database) (spec
distributed-inference-workers, task 16.3).

It applies on top of 0021 with existing rows kept, reverts to 0021, and ``PostgresCatalogStore`` keeps the build and the
options of a profile.
"""
from __future__ import annotations

import asyncio

import pytest

pytest.importorskip("sqlalchemy")
from alembic import command  # noqa: E402
from sqlalchemy import create_engine, text  # noqa: E402

from server.database import alembic_config, sqlalchemy_url, upgrade  # noqa: E402
from server.governance.catalog import ModelProfile, PostgresCatalogStore  # noqa: E402

BUILD = "loyal-explicit-post"
OPTIONS = {"ctx_size": 32768, "reasoning_format": "deepseek", "jinja": True, "temp": 0.6}


def _columns(conn) -> set:
    rows = conn.execute(
        text("SELECT column_name FROM information_schema.columns WHERE table_schema = 'pleiades' AND table_name = 'model_profiles'")
    )
    return {r[0] for r in rows}


def _version(conn) -> str:
    return conn.execute(text('SELECT version_num FROM "pleiades"."alembic_version"')).scalar_one()


def test_0022_adds_the_columns_keeps_rows_and_reverts(database_url):
    upgrade(database_url, "0021")
    engine = create_engine(sqlalchemy_url(database_url))
    with engine.begin() as conn:
        assert "llamacpp_build" not in _columns(conn)
        conn.execute(text(
            'INSERT INTO "pleiades"."model_profiles" (model, tier, multiplier, updated_by) VALUES (\'old\', 1, 1, \'admin\')'
        ))
    upgrade(database_url, "0022")
    with engine.connect() as conn:
        assert _version(conn) == "0022" and {"llamacpp_build", "llamacpp_options"} <= _columns(conn)
        row = conn.execute(text('SELECT llamacpp_build, llamacpp_options FROM "pleiades"."model_profiles" WHERE model = \'old\'')).one()
        assert row.llamacpp_build is None and row.llamacpp_options == {}  # an existing profile keeps the official build
    command.downgrade(alembic_config(database_url), "0021")
    with engine.connect() as conn:
        assert _version(conn) == "0021" and not {"llamacpp_build", "llamacpp_options"} & _columns(conn)
        assert conn.execute(text('SELECT count(*) FROM "pleiades"."model_profiles" WHERE model = \'old\'')).scalar_one() == 1
    upgrade(database_url)  # applies again
    engine.dispose()


def test_the_store_keeps_the_build_and_the_options_of_a_profile(database_url):
    upgrade(database_url)
    store = PostgresCatalogStore(database_url)
    profile = ModelProfile("hf.co/acme/tiny-gguf:Q4_K_M", "admin", llamacpp_build=BUILD, llamacpp_options=OPTIONS)
    stored = asyncio.run(store.upsert_profile(profile))
    assert (stored.llamacpp_build, dict(stored.llamacpp_options)) == (BUILD, OPTIONS)
    again = asyncio.run(store.get_profile(profile.model))
    assert (again.llamacpp_build, dict(again.llamacpp_options)) == (BUILD, OPTIONS)
    cleared = asyncio.run(store.upsert_profile(ModelProfile(profile.model, "admin")))
    assert cleared.llamacpp_build is None and dict(cleared.llamacpp_options) == {}
    assert asyncio.run(store.insert_profile_if_absent(ModelProfile("second", "admin", llamacpp_options={"top_k": 20})))
    assert dict(asyncio.run(store.get_profile("second")).llamacpp_options) == {"top_k": 20}
