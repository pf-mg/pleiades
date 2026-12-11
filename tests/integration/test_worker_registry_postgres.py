"""Worker registry and migration 0004 against a real PostgreSQL (a throwaway database).

Credentials come from ``deploy/.env`` (git-ignored). The test is skipped when the local
database is not reachable. The database is created and dropped by the test.
"""

from __future__ import annotations

import asyncio

import pytest

sqlalchemy = pytest.importorskip("sqlalchemy")
from sqlalchemy import create_engine, text  # noqa: E402
from sqlalchemy.exc import DBAPIError  # noqa: E402

from server.database import sqlalchemy_url, upgrade  # noqa: E402
from server.workers.registry import InvalidRegistrationCode, PostgresWorkerStore, WorkerRegistry  # noqa: E402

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
