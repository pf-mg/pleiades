"""Metrics read from a real PostgreSQL (a throwaway database)"""

from __future__ import annotations

import asyncio

import pytest

pytest.importorskip("sqlalchemy")
from sqlalchemy import create_engine, text  # noqa: E402

from server.database import sqlalchemy_url, upgrade  # noqa: E402
from server.observability import metrics as m  # noqa: E402


def test_snapshot_counts_queue_workers_times_and_errors(database_url):
    upgrade(database_url)
    engine = create_engine(sqlalchemy_url(database_url))
    with engine.begin() as conn:
        for worker_id, state in (("w1", "online"), ("w2", "online"), ("w3", "paused")):
            conn.execute(
                text('INSERT INTO "pleiades"."workers" (id, name, state) VALUES (:i, :i, :s)'), {"i": worker_id, "s": state}
            )
        rows = [
            ("q1", "m1", "queued", None, None, None),
            ("q2", "m1", "queued", None, None, None),
            ("q3", "m2", "queued", None, None, None),
            ("d1", "m1", "done", 1.0, 3.0, None),
            ("d2", "m1", "done", 4.0, 20.0, None),
            ("f1", "m1", "failed", 2.0, None, "worker_lost"),
            ("f2", "m2", "failed", None, None, "worker_lost"),
        ]
        for job_id, model, state, wait, run, code in rows:
            conn.execute(
                text(
                    'INSERT INTO "pleiades"."jobs" (id, user_id, model, state, created_at, started_at, finished_at, error_code) '
                    "VALUES (:id, CAST('00000000-0000-4000-8000-00000000000a' AS uuid), :model, :state, now() - interval '1 hour', "
                    "CASE WHEN CAST(:w AS float) IS NULL THEN NULL ELSE now() - interval '1 hour' + CAST(:w AS float) * interval '1 second' END, "
                    "CASE WHEN CAST(:w AS float) IS NULL OR CAST(:r AS float) IS NULL THEN NULL "
                    "ELSE now() - interval '1 hour' + (CAST(:w AS float) + CAST(:r AS float)) * interval '1 second' END, :code)"
                ),
                {"id": job_id, "model": model, "state": state, "w": wait, "r": run, "code": code},
            )
    source = m.PostgresMetricsSource(database_url)
    try:
        snap = asyncio.run(source.snapshot())
    finally:
        source.dispose()
        engine.dispose()
    assert snap.queue == {"m1": 2, "m2": 1}
    assert snap.workers == {"online": 2, "paused": 1}
    assert snap.job_errors == {"worker_lost": 2}
    wait = snap.wait["m1"]
    assert (wait.count, round(wait.total, 3)) == (3, 7.0)
    assert wait.buckets[m.BUCKETS.index(1)] == 1 and wait.buckets[m.BUCKETS.index(5)] == 3
    run = snap.run["m1"]
    assert (run.count, round(run.total, 3)) == (2, 23.0)
    assert run.buckets[m.BUCKETS.index(5)] == 1 and run.buckets[m.BUCKETS.index(30)] == 2
    assert "m2" not in snap.run
    text_ = m.render(snap)
    assert 'pleiades_queue_jobs{model="m1"} 2' in text_
    assert 'pleiades_workers{state="revoked"} 0' in text_
