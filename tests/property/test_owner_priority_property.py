"""The owner has priority on the own worker.

*For any* queue and occupation of a ``shared`` worker owned by a person:

* against the real queue, every job of the owner (plain or ``minha-gpu/...``) is delivered before any job of another
  user, and each group is delivered by priority then age;
* ``select_victim`` and ``plan_preemptions`` never choose a job of the owner as the victim.

The queue part runs against a real PostgreSQL (``PLEIADES_TEST_POSTGRES_URL``).

"""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

import pytest
from hypothesis import HealthCheck, given, settings, strategies as st

from server.scheduler.preemption import RunningJob, WaitingJob, WorkerLoad, plan_preemptions, select_victim
from server.scheduler.queue import LOW_PRIORITY

OWNER = "4d4d4d4d-0000-4000-8000-000000000004"
OTHERS = ["5e5e5e5e-0000-4000-8000-000000000005", "6f6f6f6f-0000-4000-8000-000000000006"]
MODELS = ["m1", "m2"]
OWN = "minha-gpu/"
T0 = datetime(2030, 1, 1, tzinfo=timezone.utc)


@st.composite
def _queue_scenario(draw):
    return draw(
        st.lists(
            st.tuples(
                st.sampled_from([OWNER, OWNER.upper(), *OTHERS]),
                st.sampled_from(MODELS),
                st.booleans(),  # minha-gpu/ prefix (honoured only for the owner)
                st.integers(min_value=0, max_value=12),
            ),
            min_size=1,
            max_size=10,
        )
    )


@settings(max_examples=100, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(_queue_scenario())
def test_the_owner_jobs_are_delivered_first_on_the_shared_worker(pg_database, raw_jobs):
    pytest.importorskip("sqlalchemy")
    from sqlalchemy import text  # noqa: PLC0415

    from server.scheduler.queue import PostgresJobQueue  # noqa: PLC0415

    engine, url = pg_database
    # An own-GPU job of another user could not run here at all, so it stays a plain job.
    jobs = [
        (user, (OWN if own and user.lower() == OWNER else "") + model, priority)
        for user, model, own, priority in raw_jobs
    ]
    queue = PostgresJobQueue(url, lease_seconds=30)
    try:
        with engine.begin() as conn:
            conn.execute(text('TRUNCATE "pleiades"."jobs", "pleiades"."worker_models", "pleiades"."workers" CASCADE'))
            conn.execute(
                text(
                    'INSERT INTO "pleiades"."workers" (id, name, state, mode, security, owner_user_id, sharing) '
                    "VALUES ('mine', 'mine', 'online', 'strict', CAST('{\"runtimes\": {\"ollama\": {\"ok\": true}}}' AS jsonb), "
                    "CAST(:owner AS uuid), 'shared')"
                ),
                {"owner": OWNER},
            )
            for m in MODELS:
                conn.execute(
                    text(
                        'INSERT INTO "pleiades"."worker_models" (worker_id, model, runtime, max_concurrency, fit_status) '
                        "VALUES ('mine', :m, 'ollama', 20, 'fits')"
                    ),
                    {"m": m},
                )

        async def run():
            for i, (user, model, priority) in enumerate(jobs):
                await queue.enqueue(f"j{i:02d}", user, model, {"messages": []}, priority=priority)
            order = []
            while (job := await queue.claim_next("mine", 100)) is not None:
                order.append(job.id)
            return order

        order = asyncio.run(run())

        assert sorted(order) == [f"j{i:02d}" for i in range(len(jobs))], "every job must be delivered"
        is_owner = {f"j{i:02d}": user.lower() == OWNER for i, (user, _, _) in enumerate(jobs)}
        flags = [is_owner[j] for j in order]
        assert flags == sorted(flags, reverse=True), f"a job of another user went before one of the owner: {order}"
        priority_of = {f"j{i:02d}": jobs[i][2] for i in range(len(jobs))}
        for group in (True, False):
            ranks = [(priority_of[j], j) for j in order if is_owner[j] == group]
            assert ranks == sorted(ranks), f"order inside the group is not priority then age: {ranks}"
    finally:
        queue.dispose()


@st.composite
def _preemption_scenario(draw):
    capacity = draw(st.integers(min_value=1, max_value=4))
    limits = {m: draw(st.integers(min_value=1, max_value=3)) for m in MODELS}
    users = [OWNER, OWNER.upper(), *OTHERS]
    running = []
    for i in range(draw(st.integers(min_value=0, max_value=capacity))):
        running.append(
            RunningJob(
                f"r{i}",
                "mine",
                draw(st.sampled_from(MODELS)),
                draw(st.integers(min_value=0, max_value=15)),
                T0 + timedelta(minutes=draw(st.integers(min_value=0, max_value=60))),
                draw(st.sampled_from(users)),
            )
        )
    counts: dict[str, int] = {}
    for job in running:
        counts[job.model] = counts.get(job.model, 0) + 1
    waiting = [
        WaitingJob(f"w{i}", draw(st.sampled_from(MODELS)), draw(st.sampled_from(users)), draw(st.booleans()))
        for i in range(draw(st.integers(min_value=1, max_value=4)))
    ]
    return capacity, limits, counts, running, waiting


@settings(max_examples=100, deadline=None)
@given(_preemption_scenario())
def test_the_victim_is_never_a_job_of_the_owner(scenario):
    capacity, limits, counts, running, waiting = scenario
    load = WorkerLoad("mine", capacity, limits, counts, OWNER, False)

    for job in waiting:
        victim = select_victim(job.model, [load], running, job.user_id, job.own)
        if victim is not None:
            assert (victim.user_id or "").lower() != OWNER, f"the owner was chosen as the victim: {victim}"

    for victim in plan_preemptions(waiting, [load], running):
        assert (victim.user_id or "").lower() != OWNER, f"the owner was chosen as the victim: {victim}"
