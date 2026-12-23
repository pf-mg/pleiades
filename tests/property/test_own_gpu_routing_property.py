"""Minha_GPU stays on the worker of the owner.

*For any* generated state (workers with owner, sharing mode and health, and users), against the real queue:

* a ``minha-gpu/<model>`` job is leased only to a worker whose ``owner_user_id`` is its requester (a User_Id; the e-mail label of the worker
  never counts);
* such a job that nobody leased has no online worker of its requester that serves the model (no diversion either way:
  the cluster workers that serve the same model never take it);
* ``own_worker_available`` equals the reference (an online, secure worker of the user that announces the model);
* when no such worker exists, ``JobBroker.submit`` fails with ``own_worker_unavailable`` (503) and creates no job.

The listed ``minha-gpu/...`` models of a user are covered by ``test_model_catalog_property.py``.

Runs against a real PostgreSQL (``PLEIADES_TEST_POSTGRES_URL``).

"""

from __future__ import annotations

import asyncio

import pytest
from hypothesis import HealthCheck, given, settings, strategies as st

pytest.importorskip("sqlalchemy")
from sqlalchemy import text  # noqa: E402

from server.provider.broker import JobBroker, JobFailed  # noqa: E402
from server.scheduler.queue import PostgresJobQueue  # noqa: E402

USERS = [
    "1a1a1a1a-0000-4000-8000-000000000001",
    "2b2b2b2b-0000-4000-8000-000000000002",
    "3c3c3c3c-0000-4000-8000-000000000003",
]
MODELS = ["m1", "m2"]
WORKERS = ["w0", "w1", "w2", "w3"]
OWN = "minha-gpu/"


class _Hub:
    def add_job_listener(self, listener) -> None:
        pass


@st.composite
def _scenario(draw):
    workers = {}
    for w in WORKERS[: draw(st.integers(min_value=1, max_value=4))]:
        owner = draw(st.none() | st.sampled_from(USERS))
        if owner is not None and draw(st.booleans()):
            owner = owner.upper()  # a uuid column compares without case
        workers[w] = {
            "owner": owner,
            # The label is noise: it holds the id of some user and must never make a worker "theirs".
            "label": draw(st.none() | st.sampled_from(USERS)),
            "sharing": draw(st.sampled_from(["shared", "private"])) if owner else "shared",
            "state": draw(st.sampled_from(["online", "online", "offline", "paused"])),
            "secure": draw(st.sampled_from([True, True, False])),
            "models": draw(st.lists(st.sampled_from(MODELS), unique=True, max_size=2)),
        }
    jobs = draw(
        st.lists(
            st.tuples(st.sampled_from(USERS), st.sampled_from(MODELS), st.booleans()),  # user, model, own
            min_size=1,
            max_size=8,
        )
    )
    return workers, jobs


def _reference_available(workers, user_id: str, model: str) -> bool:
    return any(
        w["state"] == "online" and w["secure"] and (w["owner"] or "").lower() == user_id and model in w["models"]
        for w in workers.values()
    )


@settings(max_examples=100, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])
@given(_scenario())
def test_own_gpu_stays_on_the_worker_of_the_owner(pg_database, scenario):
    engine, url = pg_database
    workers, jobs = scenario
    queue = PostgresJobQueue(url, lease_seconds=30)
    try:
        with engine.begin() as conn:
            conn.execute(text('TRUNCATE "pleiades"."jobs", "pleiades"."worker_models", "pleiades"."workers" CASCADE'))
            for w, spec in workers.items():
                conn.execute(
                    text(
                        'INSERT INTO "pleiades"."workers" (id, name, state, mode, security, owner_user_id, owner_email, sharing) '
                        "VALUES (:id, :id, :state, 'strict', CAST(:sec AS jsonb), CAST(:owner AS uuid), :label, :sharing)"
                    ),
                    {
                        "id": w,
                        "state": spec["state"],
                        "sec": '{"runtimes": {"ollama": {"ok": %s}}}' % ("true" if spec["secure"] else "false"),
                        "owner": spec["owner"],
                        "label": spec["label"],
                        "sharing": spec["sharing"],
                    },
                )
                for m in spec["models"]:
                    conn.execute(
                        text(
                            'INSERT INTO "pleiades"."worker_models" (worker_id, model, runtime, max_concurrency, fit_status) '
                            "VALUES (:w, :m, 'ollama', 10, 'fits')"
                        ),
                        {"w": w, "m": m},
                    )

        async def run():
            for i, (user, model, own) in enumerate(jobs):
                await queue.enqueue(f"j{i:02d}", user, (OWN if own else "") + model, {"messages": []})
            leased: dict[str, str] = {}
            for w in workers:
                while (job := await queue.claim_next(w, 100)) is not None:
                    leased[job.id] = w
            availability = {
                (u, m): await queue.own_worker_available(u, OWN + m) for u in USERS for m in MODELS
            }
            return leased, availability

        leased, availability = asyncio.run(run())

        for (user, model), available in availability.items():
            assert available == _reference_available(workers, user, model), (user, model)

        for i, (user, model, own) in enumerate(jobs):
            job_id = f"j{i:02d}"
            if not own:
                continue
            if job_id in leased:
                assert (workers[leased[job_id]]["owner"] or "").lower() == user, f"{job_id} left the owner worker"
                assert workers[leased[job_id]]["state"] == "online"
            else:
                # Not leased: no online, secure worker of the requester serves the model.
                assert not _reference_available(workers, user, model), f"{job_id} stays queued with its worker free"

        for user in USERS:
            for model in MODELS:
                if _reference_available(workers, user, model):
                    continue

                async def submit():
                    broker = JobBroker(queue, _Hub(), job_timeout=5, poll_interval=0.05)
                    async for _ in broker.submit(user, OWN + model, {}, stream=False):
                        break

                with pytest.raises(JobFailed) as raised:
                    asyncio.run(submit())
                assert (raised.value.code, raised.value.status_code) == ("own_worker_unavailable", 503)

        with engine.begin() as conn:
            total = conn.execute(text('SELECT count(*) FROM "pleiades"."jobs"')).scalar_one()
        assert total == len(jobs), "a refused own-GPU request must not create a job"
    finally:
        queue.dispose()
