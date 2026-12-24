"""Payload purge against a real PostgreSQL (a throwaway database)"""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

import pytest

sqlalchemy = pytest.importorskip("sqlalchemy")
from sqlalchemy import create_engine, text  # noqa: E402

from server.database import sqlalchemy_url, upgrade  # noqa: E402
from server.privacy.retention import PayloadPurger  # noqa: E402

NOW = datetime(2030, 1, 10, tzinfo=timezone.utc)


def add_job(conn, job_id, finished_at, state="done"):
    conn.execute(
        text(
            'INSERT INTO "pleiades"."jobs" (id, user_id, model, state, payload, finished_at) '
            "VALUES (:id, CAST('00000000-0000-4000-8000-00000000000a' AS uuid), 'm', :state, CAST(:p AS jsonb), :fin)"
        ),
        {"id": job_id, "state": state, "p": '{"messages": [{"content": "secret"}]}', "fin": finished_at},
    )
    conn.execute(
        text('INSERT INTO "pleiades"."job_checkpoints" (job_id, seq, text) VALUES (:id, 0, \'partial\')'),
        {"id": job_id},
    )


def test_purge_clears_exactly_the_jobs_finished_before_the_ttl(database_url):
    upgrade(database_url)
    engine = create_engine(sqlalchemy_url(database_url))
    purger = PayloadPurger(database_url, ttl_hours=2)
    with engine.begin() as conn:
        add_job(conn, "old", NOW - timedelta(hours=3))
        add_job(conn, "old-failed", NOW - timedelta(hours=2, minutes=1), state="failed")
        add_job(conn, "edge", NOW - timedelta(hours=2))
        add_job(conn, "recent", NOW - timedelta(minutes=30))
        add_job(conn, "running", None, state="running")
    try:
        result = asyncio.run(purger.purge(NOW))
        with engine.connect() as conn:
            payloads = dict(conn.execute(text('SELECT id, payload IS NOT NULL FROM "pleiades"."jobs"')).all())
            checkpoints = {r[0] for r in conn.execute(text('SELECT job_id FROM "pleiades"."job_checkpoints"')).all()}
            kept_rows = conn.execute(text('SELECT count(*) FROM "pleiades"."jobs"')).scalar_one()
    finally:
        purger.dispose()
        engine.dispose()
    assert payloads == {"old": False, "old-failed": False, "edge": True, "recent": True, "running": True}
    assert checkpoints == {"edge", "recent", "running"}
    assert (result.payloads, result.checkpoints) == (2, 2)
    assert kept_rows == 5
