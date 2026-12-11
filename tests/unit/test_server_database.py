"""Database URL conversion and the Alembic migration of the ``pleiades`` schema."""

from __future__ import annotations

import pytest
from alembic import command
from alembic.script import ScriptDirectory

from server.database import PLEIADES_SCHEMA, alembic_config, sqlalchemy_url


def test_prisma_options_are_dropped_and_the_driver_is_psycopg():
    url = sqlalchemy_url("postgresql://u:p%40ss@db:5432/app?schema=public&connection_limit=5&sslmode=require")
    assert url.drivername == "postgresql+psycopg"
    assert url.password == "p@ss"
    assert dict(url.query) == {"sslmode": "require"}


def test_non_postgres_url_is_rejected():
    with pytest.raises(ValueError):
        sqlalchemy_url("sqlite:///pleiades.db")


def test_there_is_a_single_head_that_creates_the_pleiades_schema(capsys):
    config = alembic_config("postgresql://u:p@db:5432/app")
    assert ScriptDirectory.from_config(config).get_heads() == ["0009"]
    command.upgrade(config, "head", sql=True)
    out = capsys.readouterr().out
    assert 'CREATE SCHEMA IF NOT EXISTS "pleiades"' in out
    assert '"pleiades"."admin_ip_allowlist"' in out
    assert '"pleiades"."usage"' in out
    assert '"pleiades"."quota_overrides"' in out
    for table in (
        "models", "model_profiles", "worker_models", "worker_allocations", "model_benchmarks",
        "workers", "registration_codes",
    ):
        assert f'CREATE TABLE IF NOT EXISTS "pleiades"."{table}"' in out
    for table in ("worker_models", "worker_allocations"):
        assert f"{table}_worker_id_fkey" in out
    assert f"{PLEIADES_SCHEMA}.alembic_version" in out
