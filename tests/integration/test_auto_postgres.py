"""Auto decision log and load probe against a real PostgreSQL (a throwaway database)."""
from __future__ import annotations

import asyncio

import pytest

pytest.importorskip("sqlalchemy")

from sqlalchemy import create_engine, text  # noqa: E402

from server.database import sqlalchemy_url, upgrade  # noqa: E402
from server.provider.auto_router import Decision, PostgresDecisionStore, PostgresLoadProbe  # noqa: E402

ANA = "0a0a0a0a-0000-4000-8000-0000000000aa"


def test_decisions_are_stored_by_user_id_without_content_or_e_mail(database_url):
    upgrade(database_url)
    store = PostgresDecisionStore(database_url)
    asyncio.run(store.add(Decision(ANA.upper(), 3, "big", True)))
    engine = create_engine(sqlalchemy_url(database_url))
    with engine.connect() as conn:
        row = conn.execute(text('SELECT user_id::text, tier, model, downgraded FROM "pleiades"."auto_decisions"')).one()
        columns = {r[0] for r in conn.execute(text(
            "SELECT column_name FROM information_schema.columns WHERE table_name = 'auto_decisions'"))}
    assert tuple(row) == (ANA, 3, "big", True)
    assert columns == {"id", "at", "user_id", "tier", "model", "downgraded"}


def test_the_database_refuses_a_tier_out_of_range(database_url):
    upgrade(database_url)
    store = PostgresDecisionStore(database_url)
    with pytest.raises(Exception):
        asyncio.run(store.add(Decision(ANA, 5, "m", False)))


def test_load_counts_open_jobs_and_the_slots_of_online_workers(database_url):
    upgrade(database_url)
    engine = create_engine(sqlalchemy_url(database_url))
    with engine.begin() as conn:
        for state in ("queued", "running", "done"):
            conn.execute(
                text('INSERT INTO "pleiades"."jobs" (id, user_id, model, state) VALUES (:i, CAST(:e AS uuid), :m, :s)'),
                {"i": f"j-{state}", "e": ANA, "m": "m1", "s": state},
            )
        for worker, state in (("w-on", "online"), ("w-off", "offline")):
            conn.execute(
                text('INSERT INTO "pleiades"."workers" (id, name, state) VALUES (:i, :i, :s)'), {"i": worker, "s": state}
            )
            conn.execute(
                text(
                    'INSERT INTO "pleiades"."worker_models" (worker_id, model, runtime, max_concurrency) '
                    "VALUES (:i, 'm1', 'ollama', 3)"
                ),
                {"i": worker},
            )
    assert asyncio.run(PostgresLoadProbe(database_url)()) == {"m1": (2, 3)}
