"""Worker registry and migration 0004 against a real PostgreSQL (a throwaway database).

Credentials come from ``deploy/.env`` (git-ignored). The test is skipped when the local
database is not reachable. The database is created and dropped by the test.
"""

from __future__ import annotations

import asyncio
import uuid
from pathlib import Path
from urllib.parse import quote

import pytest

sqlalchemy = pytest.importorskip("sqlalchemy")
from sqlalchemy import create_engine, text  # noqa: E402
from sqlalchemy.exc import DBAPIError  # noqa: E402

from server.database import sqlalchemy_url, upgrade  # noqa: E402
from server.workers.registry import InvalidRegistrationCode, PostgresWorkerStore, WorkerRegistry  # noqa: E402

ENV_FILE = Path(__file__).resolve().parents[2] / "deploy" / ".env"


def _admin_url() -> str:
    if not ENV_FILE.exists():
        pytest.skip("deploy/.env not found")
    values = {}
    for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            key, _, value = line.partition("=")
            values[key.strip()] = value.strip().strip('"').strip("'")
    if not values.get("PLEIADES_POSTGRES_PASSWORD"):
        pytest.skip("no database password in deploy/.env")
    port = values.get("PLEIADES_POSTGRES_PORT", "4002")
    return f"postgresql://pleiades:{quote(values['PLEIADES_POSTGRES_PASSWORD'])}@127.0.0.1:{port}"


@pytest.fixture()
def database_url():
    base = _admin_url()
    name = f"pleiades_test_{uuid.uuid4().hex[:8]}"
    admin = create_engine(sqlalchemy_url(f"{base}/postgres"), isolation_level="AUTOCOMMIT")
    try:
        with admin.connect() as conn:
            conn.execute(text(f'CREATE DATABASE "{name}"'))
    except DBAPIError:
        pytest.skip("local PostgreSQL is not available")
    try:
        yield f"{base}/{name}"
    finally:
        with admin.connect() as conn:
            conn.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
        admin.dispose()


def test_migration_adds_the_foreign_keys_and_single_use_codes(database_url):
    upgrade(database_url)
    engine = create_engine(sqlalchemy_url(database_url))
    registry = WorkerRegistry(PostgresWorkerStore(database_url))

    async def scenario():
        code = (await registry.create_code("admin")).code
        results = await asyncio.gather(
            *(registry.register(code, f"w{i}") for i in range(5)), return_exceptions=True
        )
        won = [r for r in results if not isinstance(r, Exception)]
        assert len(won) == 1 and all(isinstance(r, InvalidRegistrationCode) for r in results if r not in won)
        reg = won[0]
        assert (await registry.authenticate(reg.token)).id == reg.worker.id
        return reg

    reg = asyncio.run(scenario())
    with engine.begin() as conn:
        row = conn.execute(text('SELECT token_hash, state FROM "pleiades"."workers"')).one()
        assert row.token_hash != reg.token and row.state == "offline"
        conn.execute(
            text(
                'INSERT INTO "pleiades"."worker_models" (worker_id, model, runtime) VALUES (:id, \'m\', \'ollama\')'
            ),
            {"id": reg.worker.id},
        )
        conn.execute(
            text('INSERT INTO "pleiades"."worker_allocations" (worker_id, model, requested_by) VALUES (:id, \'m\', \'a\')'),
            {"id": reg.worker.id},
        )

    # A model row for a worker that does not exist is refused.
    for table, extra in (("worker_models", ", runtime"), ("worker_allocations", ", requested_by")):
        values = ":w, 'm', 'x'"
        with pytest.raises(DBAPIError):
            with engine.begin() as conn:
                conn.execute(
                    text(f'INSERT INTO "pleiades"."{table}" (worker_id, model{extra}) VALUES ({values})'),
                    {"w": "missing"},
                )

    # Unregistering revokes the token and drops the models and allocations of the worker.
    assert asyncio.run(registry.unregister(reg.worker)) is True
    assert asyncio.run(registry.authenticate(reg.token)) is None
    with engine.connect() as conn:
        assert conn.execute(text('SELECT state, token_hash FROM "pleiades"."workers"')).one() == ("revoked", None)
        assert conn.execute(text('SELECT count(*) FROM "pleiades"."worker_models"')).scalar() == 0
        assert conn.execute(text('SELECT count(*) FROM "pleiades"."worker_allocations"')).scalar() == 0
    engine.dispose()

    # Migrations can be applied again.
    upgrade(database_url)
