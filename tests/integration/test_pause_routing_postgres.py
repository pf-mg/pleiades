"""The timed pause against a real PostgreSQL: routing, capacity figures, the stores and the sweep (Requirement 24)."""
from __future__ import annotations

import asyncio
from datetime import timedelta

import pytest

sqlalchemy = pytest.importorskip("sqlalchemy")
from sqlalchemy import create_engine, text  # noqa: E402

from server.database import sqlalchemy_url, upgrade  # noqa: E402
from server.governance.model_catalog import PostgresWorkerDirectory  # noqa: E402
from server.provider.auto_router import PostgresLoadProbe  # noqa: E402
from server.scheduler.queue import PostgresJobQueue  # noqa: E402
from server.workers.hub import PostgresWorkerStateStore  # noqa: E402
from server.workers.registry import PostgresWorkerStore, WorkerRegistry  # noqa: E402

OWNER = "0a0a0a0a-0000-4000-8000-000000000001"
GUEST = "0e0e0e0e-0000-4000-8000-000000000009"
OWN = "minha-gpu/"


@pytest.fixture()
def env(database_url):
    upgrade(database_url)
    engine = create_engine(sqlalchemy_url(database_url))
    queue = PostgresJobQueue(database_url, lease_seconds=30)
    store = PostgresWorkerStateStore(database_url)
    yield engine, queue, store, database_url
    queue.dispose()
    engine.dispose()


def add_worker(engine, worker_id, *, owner=None, models=("m1",)):
    with engine.begin() as conn:
        conn.execute(
            text(
                'INSERT INTO "pleiades"."workers" (id, name, state, mode, security, last_heartbeat_at, owner_user_id, sharing) '
                "VALUES (:id, :id, 'online', 'strict', CAST('{\"runtimes\": {\"ollama\": {\"ok\": true}}}' AS jsonb), now(), "
                "CAST(:owner AS uuid), 'shared')"
            ),
            {"id": worker_id, "owner": owner},
        )
        for model in models:
            conn.execute(
                text(
                    'INSERT INTO "pleiades"."worker_models" (worker_id, model, runtime, max_concurrency, fit_status) '
                    "VALUES (:w, :m, 'ollama', 2, 'fits')"
                ),
                {"w": worker_id, "m": model},
            )


def set_pause(engine, worker_id, *, started="now()", until="now() + interval '1 hour'", seconds=3600, by="owner"):
    with engine.begin() as conn:
        conn.execute(
            text(
                'UPDATE "pleiades"."workers" SET pause_started_at = ' + started + ", pause_duration_seconds = :d, paused_until = "
                + until + ", paused_by = :by WHERE id = :id"
            ),
            {"id": worker_id, "d": seconds, "by": by},
        )


def claim(queue, worker_id):
    return asyncio.run(queue.claim_next(worker_id, 5))


def enqueue(queue, job_id, model="m1", user=GUEST):
    asyncio.run(queue.enqueue(job_id, user, model, {"messages": []}))


def test_no_job_is_claimed_while_the_deadline_is_in_the_future_even_if_the_worker_says_it_is_ready(env):
    engine, queue, _store, _url = env
    add_worker(engine, "w1")
    enqueue(queue, "j1")
    set_pause(engine, "w1")
    assert claim(queue, "w1") is None
    with engine.connect() as conn:
        assert conn.execute(text('SELECT state FROM "pleiades"."workers" WHERE id = \'w1\'')).scalar() == "online"
        assert conn.execute(text('SELECT state FROM "pleiades"."jobs" WHERE id = \'j1\'')).scalar() == "queued"


def test_claims_resume_after_the_deadline_with_no_sweep_running(env):
    engine, queue, _store, _url = env
    add_worker(engine, "w1")
    enqueue(queue, "j1")
    set_pause(engine, "w1", started="now() - interval '2 hours'", until="now() - interval '1 second'", seconds=3600)
    job = claim(queue, "w1")
    assert job is not None and job.id == "j1"


def test_a_job_that_is_running_keeps_running_and_the_allocation_is_untouched(env):
    engine, queue, _store, _url = env
    add_worker(engine, "w1")
    enqueue(queue, "j1")
    assert claim(queue, "w1") is not None
    set_pause(engine, "w1")
    with engine.connect() as conn:
        assert conn.execute(text('SELECT state FROM "pleiades"."jobs" WHERE id = \'j1\'')).scalar() == "leased"
        assert conn.execute(text('SELECT count(*) FROM "pleiades"."worker_models"')).scalar() == 1


def test_the_owner_gets_own_worker_paused_while_the_worker_is_paused_and_an_other_worker_is_not_affected(env):
    engine, queue, _store, _url = env
    add_worker(engine, "mine", owner=OWNER)
    add_worker(engine, "other")
    assert asyncio.run(queue.own_worker_available(OWNER, OWN + "m1")) is True
    assert asyncio.run(queue.own_worker_paused(OWNER, OWN + "m1")) is False
    set_pause(engine, "mine")
    assert asyncio.run(queue.own_worker_available(OWNER, OWN + "m1")) is False
    assert asyncio.run(queue.own_worker_paused(OWNER, OWN + "m1")) is True
    assert asyncio.run(queue.own_worker_paused(GUEST, OWN + "m1")) is False
    enqueue(queue, "j1", user=OWNER)
    assert claim(queue, "other").id == "j1"  # the Owner still reaches the rest of the cluster


def test_a_paused_worker_is_not_idle_hardware_and_does_not_count_for_auto_or_the_model_list(env):
    engine, queue, _store, url = env
    add_worker(engine, "w1")
    add_worker(engine, "w2")
    set_pause(engine, "w1")
    assert asyncio.run(queue.idle_hardware("m1", {"w1": 2})) is False
    assert asyncio.run(queue.idle_hardware("m1", {"w1": 2, "w2": 2})) is True
    slots = asyncio.run(PostgresLoadProbe(url)())
    assert slots["m1"] == (0, 2)  # only w2 offers slots
    offers = asyncio.run(PostgresWorkerDirectory(url, 15).offers())
    assert {o.worker_id: o.healthy for o in offers} == {"w1": False, "w2": True}


# --- the stores --------------------------------------------------------------------------------------------------


def test_the_store_sets_clears_and_refuses_on_the_database_clock(env):
    engine, _queue, store, _url = env
    add_worker(engine, "w1")

    async def scenario():
        started = await store.start_pause("w1", 1800, "owner")
        again = await store.start_pause("w1", 3600, "admin")
        wrong = await store.end_pause("w1", only_by="admin")
        current = await store.current_pause("w1")
        ended = await store.end_pause("w1", only_by="owner")
        after = await store.current_pause("w1")
        missing = await store.start_pause("ghost", 1800, "admin")
        return started, again, wrong, current, ended, after, missing

    started, again, wrong, current, ended, after, missing = asyncio.run(scenario())
    assert started.state.duration_seconds == 1800 and started.state.remaining(started.server_time) == 1800
    assert (again.code, again.state.paused_by) == ("already_paused", "owner")
    assert wrong.code == "pause_set_by_admin"
    assert current.state is not None and ended.state is not None and after.state is None
    assert missing.code == "worker_not_found"


def test_the_database_sweep_clears_an_expired_pause_whatever_the_state_of_the_worker(env):
    engine, _queue, store, _url = env
    add_worker(engine, "w1")
    add_worker(engine, "w2")
    set_pause(engine, "w1", started="now() - interval '2 hours'", until="now() - interval '1 minute'", seconds=3600, by="admin")
    set_pause(engine, "w2")
    with engine.begin() as conn:
        conn.execute(text("UPDATE \"pleiades\".\"workers\" SET state = 'offline' WHERE id = 'w1'"))
    expired = asyncio.run(store.expire_pauses())
    assert [(e.worker_id, e.state.paused_by) for e in expired] == [("w1", "admin")]
    assert asyncio.run(store.expire_pauses()) == []
    assert asyncio.run(store.current_pause("w2")).state is not None


def test_unregistering_a_worker_clears_its_pause_in_the_same_step_that_revokes_the_token(env):
    engine, _queue, store, url = env
    registry = WorkerRegistry(PostgresWorkerStore(url))
    worker = asyncio.run(registry.register((asyncio.run(registry.create_code("admin"))).code, "w1")).worker
    asyncio.run(store.start_pause(worker.id, 1800, "owner"))
    assert asyncio.run(registry.unregister(worker)) is True
    with engine.connect() as conn:
        row = conn.execute(text('SELECT state, paused_until, paused_by FROM "pleiades"."workers" WHERE id = :id'), {"id": worker.id}).one()
    assert tuple(row) == ("revoked", None, None)
    assert asyncio.run(store.start_pause(worker.id, 1800, "admin")).code == "worker_revoked"


def test_a_pause_never_outlives_the_eight_hour_cap_in_the_database(env):
    engine, _queue, store, _url = env
    add_worker(engine, "w1")
    started = asyncio.run(store.start_pause("w1", 28800, "admin"))
    assert started.state.paused_until - started.state.started_at == timedelta(hours=8)
