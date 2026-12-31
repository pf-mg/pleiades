"""No job is delivered to two workers.

*For any* set of queued jobs and online or offline workers, with concurrent claimers (one task per worker, each
claiming until the queue gives it nothing), then a final sequential drain:

* a job is leased to at most one worker, and its row names exactly that worker (``FOR UPDATE SKIP LOCKED``);
* a worker receives a job only when it is online, its model row has ``fit_status = 'fits'`` and it is not in the
  job's ``excluded_workers``;
* a worker never holds more active jobs than the capacity it announced or than the ``max_concurrency`` of the model;
* the queue is not left starved: no queued job remains that an eligible worker with a free slot could take.

This runs against a real PostgreSQL (``SKIP LOCKED`` has no in-memory equivalent). It needs
``PLEIADES_TEST_POSTGRES_URL`` (``postgresql://user:pass@host:port``, no database name) and creates and drops one
throwaway database. Each example writes rows and runs concurrent transactions, so each example costs about 0.2 s; 100 examples keep the run near 20 s.

"""

from __future__ import annotations

import asyncio
import os
import uuid
from datetime import datetime, timezone

import pytest
from hypothesis import HealthCheck, given, settings, strategies as st

pytest.importorskip("sqlalchemy")
from sqlalchemy import create_engine, text  # noqa: E402

from server.database import sqlalchemy_url, upgrade  # noqa: E402
from server.scheduler.queue import PostgresJobQueue, claim_eligible  # noqa: E402

T0 = datetime(2030, 1, 1, tzinfo=timezone.utc)
MODELS = ["m1", "m2"]
WORKERS = ["w0", "w1", "w2", "w3"]


@pytest.fixture(scope="module")
def db():
    base = os.environ.get("PLEIADES_TEST_POSTGRES_URL", "").strip().rstrip("/")
    if not base:
        pytest.skip("PLEIADES_TEST_POSTGRES_URL is not set")
    name = f"pleiades_pbt_{uuid.uuid4().hex[:8]}"
    admin = create_engine(sqlalchemy_url(f"{base}/postgres"), isolation_level="AUTOCOMMIT")
    with admin.connect() as conn:
        conn.execute(text(f'CREATE DATABASE "{name}"'))
    url = f"{base}/{name}"
    upgrade(url)
    engine = create_engine(sqlalchemy_url(url))
    queue = PostgresJobQueue(url, lease_seconds=30, clock=lambda: T0)
    try:
        yield engine, queue
    finally:
        queue.dispose()
        engine.dispose()
        with admin.connect() as conn:
            conn.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
        admin.dispose()


@st.composite
def _scenario(draw):
    workers = {}
    for w in WORKERS[: draw(st.integers(min_value=2, max_value=4))]:
        workers[w] = {
            "state": draw(st.sampled_from(["online", "online", "online", "paused", "offline"])),
            "capacity": draw(st.integers(min_value=1, max_value=4)),
            "models": {
                m: {"limit": draw(st.integers(min_value=1, max_value=3)), "fit": draw(st.sampled_from(["fits", "fits", "fits", "too_large", "unknown_vram"]))}
                for m in draw(st.lists(st.sampled_from(MODELS), min_size=1, max_size=2, unique=True))
            },
        }
    jobs = draw(
        st.lists(
            st.tuples(
                st.sampled_from(MODELS),
                st.integers(min_value=0, max_value=10),  # priority
                st.lists(st.sampled_from(sorted(workers)), max_size=2, unique=True),  # excluded workers
            ),
            min_size=1,
            max_size=10,
        )
    )
    return workers, jobs


def _setup(engine, queue, workers, jobs):
    with engine.begin() as conn:
        conn.execute(text('TRUNCATE "pleiades"."jobs", "pleiades"."worker_models", "pleiades"."workers" CASCADE'))
        for w, spec in workers.items():
            conn.execute(
                text(
                    'INSERT INTO "pleiades"."workers" (id, name, state, mode, security) '
                    "VALUES (:id, :id, :state, 'strict', CAST('{\"runtimes\": {\"ollama\": {\"ok\": true}}}' AS jsonb))"
                ),
                {"id": w, "state": spec["state"]},
            )
            for model, info in spec["models"].items():
                conn.execute(
                    text(
                        'INSERT INTO "pleiades"."worker_models" (worker_id, model, runtime, max_concurrency, fit_status) '
                        "VALUES (:w, :m, 'ollama', :c, :fit)"
                    ),
                    {"w": w, "m": model, "c": info["limit"], "fit": info["fit"]},
                )

    async def enqueue_all():
        for i, (model, priority, _) in enumerate(jobs):
            await queue.enqueue(f"j{i:02d}", "1a1a1a1a-0000-4000-8000-000000000001", model, {"messages": []}, priority=priority)

    asyncio.run(enqueue_all())
    with engine.begin() as conn:
        for i, (_, _, excluded) in enumerate(jobs):
            conn.execute(
                text('UPDATE "pleiades"."jobs" SET excluded_workers = CAST(:ex AS text[]) WHERE id = :id'),
                {"ex": excluded, "id": f"j{i:02d}"},
            )


async def _claim_all(queue, workers):
    claimed: list[tuple[str, str]] = []  # (worker, job) as returned by claim_next

    async def drain(worker):
        while (job := await queue.claim_next(worker, workers[worker]["capacity"])) is not None:
            claimed.append((worker, job.id))
            await asyncio.sleep(0)

    await asyncio.gather(*(drain(w) for w in workers))  # concurrent claimers
    for w in workers:  # final sequential pass
        await drain(w)
    return claimed


@settings(max_examples=100, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(_scenario())
def test_no_job_is_delivered_to_two_workers(db, scenario):
    engine, queue = db
    workers, jobs = scenario
    _setup(engine, queue, workers, jobs)

    claimed = asyncio.run(_claim_all(queue, workers))

    job_ids = [job for _, job in claimed]
    assert len(job_ids) == len(set(job_ids)), f"a job was delivered twice: {claimed}"
    with engine.begin() as conn:
        rows = {r.id: r for r in conn.execute(text('SELECT id, model, state, worker_id, excluded_workers FROM "pleiades"."jobs"'))}
    holder = {j: w for w, j in claimed}
    for job_id, row in rows.items():
        if job_id in holder:
            assert (row.state, row.worker_id) == ("leased", holder[job_id])
        else:
            assert (row.state, row.worker_id) == ("queued", None)

    load: dict[str, dict[str, int]] = {w: {} for w in workers}
    for worker, job_id in claimed:
        row = rows[job_id]
        spec = workers[worker]
        assert spec["state"] == "online"
        assert row.model in spec["models"]
        assert claim_eligible(
            job_model=row.model,
            job_user_id="user-1",
            owner_user_id=None,
            sharing="shared",
            fit_status=spec["models"][row.model]["fit"],
            catalog_state=None,
            worker_id=worker,
            excluded_workers=row.excluded_workers,
        )
        load[worker][row.model] = load[worker].get(row.model, 0) + 1
    for worker, per_model in load.items():
        assert sum(per_model.values()) <= workers[worker]["capacity"]
        for model, count in per_model.items():
            assert count <= workers[worker]["models"][model]["limit"]

    for job_id, row in rows.items():
        if job_id in holder:
            continue
        for worker, spec in workers.items():
            info = spec["models"].get(row.model)
            if spec["state"] != "online" or info is None:
                continue
            if not claim_eligible(
                job_model=row.model,
                job_user_id="user-1",
                owner_user_id=None,
                sharing="shared",
                fit_status=info["fit"],
                catalog_state=None,
                worker_id=worker,
                excluded_workers=row.excluded_workers,
            ):
                continue
            busy = sum(load[worker].values()) >= spec["capacity"] or load[worker].get(row.model, 0) >= info["limit"]
            assert busy, f"job {job_id} stays queued while {worker} has a free slot for {row.model}"

