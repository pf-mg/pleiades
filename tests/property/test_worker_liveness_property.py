"""A worker without a heartbeat loses its jobs.

*For any* set of workers whose last heartbeat is ``age`` seconds old and any set of active jobs, a worker is
unavailable after (and only after) three heartbeat intervals without a heartbeat, and exactly the active
(``leased`` or ``running``) jobs of the unavailable workers go back to the queue, each counting one
``worker_lost`` failure. Jobs of live workers and jobs that are not active stay untouched.

"""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

from hypothesis import given, settings, strategies as st

from server.scheduler import retry
from server.workers.hub import MISSED_INTERVALS, OFFLINE, ONLINE, PAUSED, MemoryWorkerStateStore, WorkerHub
from server.workers.protocol import Hello

NOW = datetime(2030, 1, 1, tzinfo=timezone.utc)
WORKERS = ["w0", "w1", "w2", "w3"]
JOB_STATES = ["leased", "running", "queued", "done", "failed"]


def _hello() -> Hello:
    return Hello(
        worker_id=None, version="test", runtimes=(), models=(), security={}, mode="strict", hardware={}
    )


@st.composite
def _scenario(draw):
    interval = draw(st.integers(min_value=1, max_value=60))
    limit = MISSED_INTERVALS * interval
    ages = {
        w: draw(
            st.one_of(
                st.integers(min_value=0, max_value=limit * 2),
                st.sampled_from([limit - 1, limit, limit + 1]),
            )
        )
        for w in WORKERS
    }
    states = {w: draw(st.sampled_from([ONLINE, PAUSED])) for w in WORKERS}
    jobs = draw(
        st.lists(
            st.tuples(st.sampled_from(WORKERS), st.sampled_from(JOB_STATES), st.integers(min_value=0, max_value=3)),
            max_size=12,
        )
    )
    return interval, ages, states, jobs


@settings(max_examples=100, deadline=None)
@given(_scenario())
def test_stale_workers_lose_exactly_their_active_jobs(scenario):
    interval, ages, states, jobs = scenario
    limit = MISSED_INTERVALS * interval

    async def run():
        store = MemoryWorkerStateStore(WORKERS)
        hub = WorkerHub(None, store, heartbeat_interval=interval, clock=lambda: NOW)  # type: ignore[arg-type]
        assert hub.stale_after_seconds == limit
        for w in WORKERS:
            assert await store.connect(w, _hello(), NOW - timedelta(seconds=ages[w]))
            if states[w] == PAUSED:
                await store.set_paused(w, True)
        for i, (worker, state, attempt) in enumerate(jobs):
            store.jobs[f"j{i}"] = {"worker_id": worker, "state": state, "attempt": attempt}
        before = {k: dict(v) for k, v in store.jobs.items()}

        expired = await hub.sweep()

        stale = {w for w in WORKERS if ages[w] > limit}
        assert set(expired) == stale
        for w in WORKERS:
            assert store.rows[w].state == (OFFLINE if w in stale else states[w])
        for job_id, old in before.items():
            new = store.jobs[job_id]
            lost = old["worker_id"] in stale and old["state"] in ("leased", "running")
            if not lost:
                assert new == old
                continue
            decision = retry.decide(old["attempt"], retry.WORKER_LOST, NOW)
            assert new["state"] == decision.state
            assert new["attempt"] == old["attempt"] + 1
            assert new["error_code"] == retry.WORKER_LOST
            if decision.state == retry.STATE_QUEUED:
                assert new["worker_id"] is None

    asyncio.run(run())
