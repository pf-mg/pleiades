"""Auto decision log and load probe against a real PostgreSQL (a throwaway database)."""
from __future__ import annotations

import asyncio

import pytest

pytest.importorskip("sqlalchemy")

from sqlalchemy import create_engine, text  # noqa: E402

from server.database import sqlalchemy_url, upgrade  # noqa: E402
from server.provider.auto_router import Decision, PostgresDecisionStore, PostgresLoadProbe  # noqa: E402


def test_decisions_are_stored_without_content_and_with_a_lower_case_e_mail(database_url):
    upgrade(database_url)
    store = PostgresDecisionStore(database_url)
    asyncio.run(store.add(Decision("User-Ana", 3, "big", True)))
    engine = create_engine(sqlalchemy_url(database_url))
    with engine.connect() as conn:
        row = conn.execute(text('SELECT email, tier, model, downgraded FROM "pleiades"."auto_decisions"')).one()
        columns = {r[0] for r in conn.execute(text(
            "SELECT column_name FROM information_schema.columns WHERE table_name = 'auto_decisions'"))}
    assert tuple(row) == ("user-ana", 3, "big", True)
    assert columns == {"id", "at", "email", "user_id", "tier", "model", "downgraded"}


def test_the_database_refuses_a_tier_out_of_range(database_url):
    upgrade(database_url)
    store = PostgresDecisionStore(database_url)
    with pytest.raises(Exception):
        asyncio.run(store.add(Decision("user-a", 5, "m", False)))


def test_load_counts_open_jobs_and_the_slots_of_online_workers(database_url):
    upgrade(database_url)
    engine = create_engine(sqlalchemy_url(database_url))
    with engine.begin() as conn:
        for state in ("queued", "running", "done"):
            conn.execute(
                text('INSERT INTO "pleiades"."jobs" (id, email, model, state) VALUES (:i, :e, :m, :s)'),
                {"i": f"j-{state}", "e": "user-a", "m": "m1", "s": state},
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
