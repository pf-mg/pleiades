"""The purge deletes exactly what is past the TTL.

*For any* set of jobs with varied ages and any TTL, ``PayloadPurger.purge(now)`` clears the payload and the checkpoints
of exactly the jobs that finished more than the TTL ago, and keeps the payload and checkpoints of every other job
(finished within the TTL, finished exactly at the TTL, or not finished). No job row is deleted.

Runs against a real PostgreSQL (``PLEIADES_TEST_POSTGRES_URL``).

"""

from __future__ import annotations

import asyncio
import json
from datetime import datetime, timedelta, timezone

import pytest
from hypothesis import HealthCheck, given, settings, strategies as st

pytest.importorskip("sqlalchemy")
from sqlalchemy import text  # noqa: E402

from server.privacy.retention import PayloadPurger  # noqa: E402

NOW = datetime(2030, 6, 1, 12, 0, tzinfo=timezone.utc)
TERMINAL = ["done", "failed", "max_retries_exceeded", "cancelled"]
ACTIVE = ["queued", "leased", "running", "preempted"]


@st.composite
def _scenario(draw):
    ttl_minutes = draw(st.integers(min_value=0, max_value=72 * 60))
    jobs = []
    for _ in range(draw(st.integers(min_value=0, max_value=10))):
        finished = draw(st.booleans())
        if finished:
            # Ages cluster around the TTL so that the boundary (age == TTL, age == TTL + 1 minute) is exercised.
            age = draw(
                st.one_of(
                    st.integers(min_value=0, max_value=100 * 60),
                    st.sampled_from([max(0, ttl_minutes - 1), ttl_minutes, ttl_minutes + 1]),
                )
            )
            state = draw(st.sampled_from(TERMINAL))
        else:
            age = None
            state = draw(st.sampled_from(ACTIVE))
        jobs.append({"state": state, "age": age, "checkpoints": draw(st.integers(min_value=0, max_value=3))})
    return ttl_minutes, jobs


@settings(max_examples=100, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(_scenario())
def test_purge_deletes_exactly_what_passed_the_ttl(pg_database, scenario):
    engine, url = pg_database
    ttl_minutes, jobs = scenario

    with engine.begin() as conn:
        conn.execute(text('TRUNCATE "pleiades"."job_checkpoints", "pleiades"."jobs" CASCADE'))
        for i, job in enumerate(jobs):
            finished_at = None if job["age"] is None else NOW - timedelta(minutes=job["age"])
            conn.execute(
                text(
                    'INSERT INTO "pleiades"."jobs" (id, user_id, model, state, payload, finished_at) '
                    "VALUES (:id, CAST('1a1a1a1a-0000-4000-8000-000000000001' AS uuid), 'm1', :state, CAST(:payload AS jsonb), :fin)"
                ),
                {"id": f"j{i}", "state": job["state"], "payload": json.dumps({"i": i}), "fin": finished_at},
            )
            for seq in range(job["checkpoints"]):
                conn.execute(
                    text('INSERT INTO "pleiades"."job_checkpoints" (job_id, seq, text) VALUES (:id, :seq, \'t\')'),
                    {"id": f"j{i}", "seq": seq},
                )

    purger = PayloadPurger(url, ttl_minutes / 60.0, clock=lambda: NOW)
    try:
        result = asyncio.run(purger.purge(NOW))
    finally:
        purger.dispose()

    def expired(job) -> bool:
        return job["age"] is not None and job["age"] > ttl_minutes

    with engine.begin() as conn:
        payloads = {r.id: r.payload for r in conn.execute(text('SELECT id, payload FROM "pleiades"."jobs"'))}
        counts = {
            r.job_id: r.n
            for r in conn.execute(
                text('SELECT job_id, count(*) AS n FROM "pleiades"."job_checkpoints" GROUP BY job_id')
            )
        }
    assert set(payloads) == {f"j{i}" for i in range(len(jobs))}, "the purge must not delete job rows"
    for i, job in enumerate(jobs):
        if expired(job):
            assert payloads[f"j{i}"] is None, f"j{i} (age {job['age']} > ttl {ttl_minutes}) kept its payload"
            assert counts.get(f"j{i}", 0) == 0, f"j{i} kept its checkpoints"
        else:
            assert payloads[f"j{i}"] == {"i": i}, f"j{i} (age {job['age']}, ttl {ttl_minutes}) lost its payload"
            assert counts.get(f"j{i}", 0) == job["checkpoints"], f"j{i} lost checkpoints"
    assert result.payloads == sum(expired(j) for j in jobs)
    assert result.checkpoints == sum(j["checkpoints"] for j in jobs if expired(j))
