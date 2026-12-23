"""The Postgres job queue against a real PostgreSQL (a throwaway database)."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

import pytest

sqlalchemy = pytest.importorskip("sqlalchemy")
from sqlalchemy import create_engine, text  # noqa: E402

from server.database import sqlalchemy_url, upgrade  # noqa: E402
from server.scheduler.queue import PostgresJobQueue  # noqa: E402

T0 = datetime(2030, 1, 1, tzinfo=timezone.utc)
OWN_GPU = "minha-gpu/"
# Users are Rocket Web ``user.id`` values. The queue matches them with ``workers.owner_user_id``.
A = "0a0a0a0a-0000-4000-8000-000000000001"
B = "0b0b0b0b-0000-4000-8000-000000000002"
C = "0c0c0c0c-0000-4000-8000-000000000003"
GUEST = "0e0e0e0e-0000-4000-8000-000000000009"
A_LABEL = "ana" + chr(64) + "example.test"


class Clock:
    def __init__(self) -> None:
        self.now = T0

    def __call__(self) -> datetime:
        return self.now


@pytest.fixture()
def env(database_url):
    upgrade(database_url)
    engine = create_engine(sqlalchemy_url(database_url))
    clock = Clock()
    queue = PostgresJobQueue(database_url, lease_seconds=30, clock=clock)
    yield engine, queue, clock
    queue.dispose()
    engine.dispose()


def add_worker(engine, worker_id, models, *, state="online", mode="strict", ok=True, runtime="ollama"):
    security = '{"runtimes": {"%s": {"ok": %s}}}' % (runtime, "true" if ok else "false")
    with engine.begin() as conn:
        conn.execute(
            text(
                'INSERT INTO "pleiades"."workers" (id, name, state, mode, security) '
                "VALUES (:id, :id, :state, :mode, CAST(:sec AS jsonb))"
            ),
            {"id": worker_id, "state": state, "mode": mode, "sec": security},
        )
        for model, concurrency in models.items():
            conn.execute(
                text(
                    'INSERT INTO "pleiades"."worker_models" (worker_id, model, runtime, max_concurrency, fit_status) '
                    "VALUES (:w, :m, :r, :c, 'fits')"
                ),
                {"w": worker_id, "m": model, "r": runtime, "c": concurrency},
            )


def claim(queue, worker_id, capacity=10):
    return asyncio.run(queue.claim_next(worker_id, capacity))


def enqueue(queue, job_id, model="m1", **kwargs):
    asyncio.run(queue.enqueue(job_id, "user-1", model, {"messages": []}, **kwargs))


def job_state(engine, job_id):
    with engine.begin() as conn:
        return conn.execute(text('SELECT state, worker_id FROM "pleiades"."jobs" WHERE id = :id'), {"id": job_id}).one()


def test_claim_leases_by_priority_then_age_and_skips_other_models(env):
    engine, queue, _ = env
    add_worker(engine, "w1", {"m1": 5})
    enqueue(queue, "low", priority=10)
    enqueue(queue, "other-model", model="m2")
    enqueue(queue, "first")
    enqueue(queue, "second")

    first, second, third = claim(queue, "w1"), claim(queue, "w1"), claim(queue, "w1")
    assert (first.id, second.id, third.id) == ("first", "second", "low")
    assert first.worker_id == "w1" and first.lease_expires_at == T0 + timedelta(seconds=30)
    assert first.payload == {"messages": []}
    assert claim(queue, "w1") is None
    assert tuple(job_state(engine, "other-model")) == ("queued", None)
    assert tuple(job_state(engine, "first")) == ("leased", "w1")


def test_not_before_delays_the_claim(env):
    engine, queue, clock = env
    add_worker(engine, "w1", {"m1": 5})
    enqueue(queue, "later", not_before=T0 + timedelta(seconds=10))
    assert claim(queue, "w1") is None
    clock.now = T0 + timedelta(seconds=10)
    assert claim(queue, "w1").id == "later"


def test_limits_per_worker_and_per_model(env):
    engine, queue, _ = env
    add_worker(engine, "w1", {"m1": 1, "m2": 2})
    for i in range(3):
        enqueue(queue, f"a{i}", model="m1")
    for i in range(3):
        enqueue(queue, f"b{i}", model="m2")

    # m1 allows one job at a time, so the next claims go to m2.
    assert claim(queue, "w1").model == "m1"
    assert [claim(queue, "w1").model, claim(queue, "w1").model] == ["m2", "m2"]
    assert claim(queue, "w1") is None
    # The worker capacity (ready) caps the total even when the model has room.
    add_worker(engine, "w2", {"m2": 5})
    assert claim(queue, "w2", capacity=1).model == "m2"
    assert claim(queue, "w2", capacity=1) is None
    assert claim(queue, "w2", capacity=0) is None


def test_only_online_workers_with_secure_runtime_or_warn_only(env):
    engine, queue, _ = env
    add_worker(engine, "paused", {"m1": 1}, state="paused")
    add_worker(engine, "revoked", {"m1": 1}, state="revoked")
    add_worker(engine, "unsafe", {"m1": 1}, ok=False)
    add_worker(engine, "warn", {"m1": 1}, ok=False, mode="warn_only")
    enqueue(queue, "j1")
    assert claim(queue, "missing") is None
    for worker in ("paused", "revoked", "unsafe"):
        assert claim(queue, worker) is None
    assert claim(queue, "warn").id == "j1"


def test_lease_expiry_requeues_and_the_old_worker_cannot_renew(env):
    engine, queue, clock = env
    add_worker(engine, "w1", {"m1": 1})
    add_worker(engine, "w2", {"m1": 1})
    enqueue(queue, "j1")
    assert claim(queue, "w1").id == "j1"
    assert asyncio.run(queue.mark_running("j1", "w2")) is False
    assert asyncio.run(queue.mark_running("j1", "w1")) is True
    clock.now = T0 + timedelta(seconds=20)
    assert asyncio.run(queue.renew_lease("j1", "w1")) is True
    clock.now = T0 + timedelta(seconds=49)
    assert asyncio.run(queue.requeue_expired()) == []
    clock.now = T0 + timedelta(seconds=51)
    assert asyncio.run(queue.requeue_expired()) == ["j1"]
    assert tuple(job_state(engine, "j1")) == ("queued", None)
    assert asyncio.run(queue.renew_lease("j1", "w1")) is False
    assert claim(queue, "w2") is None  # waits 10 s before the next attempt
    clock.now = T0 + timedelta(seconds=61)
    assert claim(queue, "w2").id == "j1"


def job_retry(engine, job_id):
    with engine.begin() as conn:
        return conn.execute(
            text('SELECT state, attempt, not_before, error_code, worker_id FROM "pleiades"."jobs" WHERE id = :id'),
            {"id": job_id},
        ).one()


def test_worker_errors_follow_the_retry_schedule_and_pick_a_worker_again(env):
    engine, queue, clock = env
    add_worker(engine, "w1", {"m1": 1})
    add_worker(engine, "w2", {"m1": 1})
    enqueue(queue, "j1")
    owner = "w1"
    for attempt, delay in enumerate((10, 30, 90)):
        assert claim(queue, owner).id == "j1"
        assert asyncio.run(queue.fail("j1", owner, "runtime_unavailable")) == "queued"
        row = job_retry(engine, "j1")
        assert (row.state, row.attempt, row.error_code, row.worker_id) == ("queued", attempt + 1, "runtime_unavailable", None)
        assert row.not_before == clock.now + timedelta(seconds=delay)
        assert claim(queue, "w1") is None and claim(queue, "w2") is None
        clock.now += timedelta(seconds=delay)
        owner = "w2" if owner == "w1" else "w1"  # the next attempt goes to the other worker
    assert claim(queue, owner).attempt == 3
    assert asyncio.run(queue.fail("j1", owner, "timeout")) == "max_retries_exceeded"
    row = job_retry(engine, "j1")
    assert (row.state, row.attempt, row.worker_id) == ("max_retries_exceeded", 4, owner)
    assert claim(queue, "w1") is None and claim(queue, "w2") is None


def test_a_non_retryable_error_fails_the_job_at_once_and_only_for_the_lease_holder(env):
    engine, queue, _ = env
    add_worker(engine, "w1", {"m1": 1})
    add_worker(engine, "w2", {"m1": 1})
    enqueue(queue, "j1")
    assert claim(queue, "w1").id == "j1"
    assert asyncio.run(queue.fail("j1", "w2", "invalid_request")) is None
    assert asyncio.run(queue.fail("j1", "w1", "model_not_found", retryable=True)) == "failed"
    row = job_retry(engine, "j1")
    assert (row.state, row.attempt, row.error_code) == ("failed", 0, "model_not_found")


def test_expired_leases_count_attempts_and_end_in_max_retries_exceeded(env):
    engine, queue, clock = env
    add_worker(engine, "w1", {"m1": 1})
    enqueue(queue, "j1")
    for delay in (0, 10, 30, 90):
        clock.now += timedelta(seconds=delay)
        job = claim(queue, "w1")
        assert job is not None
        clock.now += timedelta(seconds=31)
        assert asyncio.run(queue.requeue_expired()) == ["j1"]
    row = job_retry(engine, "j1")
    assert (row.state, row.attempt, row.error_code) == ("max_retries_exceeded", 4, "lease_expired")


def test_concurrent_claims_never_share_a_job(env):
    engine, queue, _ = env
    workers = [f"w{i}" for i in range(6)]
    for worker in workers:
        add_worker(engine, worker, {"m1": 20})
    for i in range(30):
        enqueue(queue, f"j{i:02d}")

    async def drain(worker):
        got = []
        while (job := await queue.claim_next(worker, 20)) is not None:
            got.append(job.id)
        return got

    async def main():
        return await asyncio.gather(*(drain(w) for w in workers))

    results = asyncio.run(main())
    claimed = [j for part in results for j in part]
    assert len(claimed) == 30 and len(set(claimed)) == 30


# -- personal workers --


def make_personal(engine, worker_id, owner, models, sharing="shared"):
    add_worker(engine, worker_id, models)
    with engine.begin() as conn:
        conn.execute(
            text('UPDATE "pleiades"."workers" SET owner_user_id = CAST(:o AS uuid), sharing = :s WHERE id = :id'),
            {"o": owner, "s": sharing, "id": worker_id},
        )


def enqueue_for(queue, job_id, email, model, **kwargs):
    asyncio.run(queue.enqueue(job_id, email, model, {"messages": []}, **kwargs))


def test_an_own_gpu_job_goes_only_to_the_worker_of_its_owner(env):
    engine, queue, _ = env
    add_worker(engine, "farm", {"m1": 5})
    make_personal(engine, "other", B, {"m1": 5})
    make_personal(engine, "mine", A.upper(), {"m1": 5})
    enqueue_for(queue, "own", A, "minha-gpu/m1", priority=-10)

    assert claim(queue, "farm") is None
    assert claim(queue, "other") is None
    job = claim(queue, "mine")
    assert job.id == "own" and job.model == "minha-gpu/m1"


def test_the_jobs_of_the_owner_go_before_the_others_on_a_shared_worker(env):
    engine, queue, _ = env
    make_personal(engine, "mine", A, {"m1": 5})
    enqueue_for(queue, "guest", GUEST, "m1")
    enqueue_for(queue, "owner-late", A, "m1", priority=10)
    enqueue_for(queue, "own-gpu", A, "minha-gpu/m1", priority=-10)
    assert [claim(queue, "mine").id for _ in range(3)] == ["own-gpu", "owner-late", "guest"]


def test_a_private_worker_takes_only_the_jobs_of_its_owner(env):
    engine, queue, _ = env
    make_personal(engine, "mine", A, {"m1": 5}, sharing="private")
    enqueue_for(queue, "guest", GUEST, "m1")
    assert claim(queue, "mine") is None
    enqueue_for(queue, "owner", A, "m1")
    assert claim(queue, "mine").id == "owner"


def test_the_email_label_of_a_worker_matches_nobody_without_owner_user_id(env):
    """No e-mail fallback: a worker with only ``owner_email`` serves nobody when private and no ``minha-gpu/`` job."""
    engine, queue, _ = env
    for worker_id, sharing in (("private", "private"), ("shared", "shared")):
        add_worker(engine, worker_id, {"m1": 5})
        with engine.begin() as conn:
            conn.execute(
                text('UPDATE "pleiades"."workers" SET owner_email = :e, sharing = :s WHERE id = :id'),
                {"e": A_LABEL, "s": sharing, "id": worker_id},
            )
    enqueue_for(queue, "own", A_LABEL, "minha-gpu/m1", priority=-10)
    enqueue_for(queue, "by-email", A_LABEL, "m1")
    assert claim(queue, "private") is None
    assert claim(queue, "shared").id == "by-email"
    assert claim(queue, "shared") is None
    assert asyncio.run(queue.own_worker_available(A_LABEL, "minha-gpu/m1")) is False
    assert asyncio.run(queue.own_worker_available(A, "minha-gpu/m1")) is False


def test_own_jobs_count_against_the_model_limit_of_the_worker(env):
    engine, queue, _ = env
    make_personal(engine, "mine", A, {"m1": 1})
    enqueue_for(queue, "own", A, "minha-gpu/m1", priority=-10)
    enqueue_for(queue, "plain", A, "m1")
    assert claim(queue, "mine").id == "own"
    assert claim(queue, "mine") is None


def test_own_worker_available_needs_an_online_worker_of_the_person_with_the_model(env):
    engine, queue, _ = env
    make_personal(engine, "mine", A, {"m1": 1})
    make_personal(engine, "off", C, {"m1": 1})
    with engine.begin() as conn:
        conn.execute(text('UPDATE "pleiades"."workers" SET state = \'offline\' WHERE id = \'off\''))

    def available(user_id, model):
        return asyncio.run(queue.own_worker_available(user_id, model))

    assert available(A.upper(), "minha-gpu/m1")
    assert not available(A, "minha-gpu/m2")
    assert not available(C, "minha-gpu/m1")
    assert not available(GUEST, "minha-gpu/m1")
    assert not available("", "minha-gpu/m1")
    assert not available(A_LABEL, "minha-gpu/m1")


def test_the_preemption_snapshot_marks_own_jobs_and_the_owner_of_a_worker(env):
    engine, queue, _ = env
    make_personal(engine, "mine", A, {"m1": 1})
    enqueue_for(queue, "guest", GUEST, "m1", priority=10)
    assert claim(queue, "mine").id == "guest"
    asyncio.run(queue.mark_running("guest", "mine"))
    enqueue_for(queue, "own", A, "minha-gpu/m1", priority=-10)

    snapshot = asyncio.run(queue.preemption_snapshot({"mine": 1}))
    assert [(w.job_id, w.model, w.own) for w in snapshot.waiting] == [("own", "m1", True)]
    assert snapshot.loads[0].owner == A and not snapshot.loads[0].private
    assert [(r.job_id, r.email) for r in snapshot.running] == [("guest", GUEST)]


# -- Fit_Status and claim_eligible --


def test_claim_next_matches_claim_eligible_for_every_combination(env):
    """The SQL filter of ``claim_next`` and the pure ``claim_eligible`` agree.

    The worker is unmanaged (it has no ``worker_allocations`` row): the models it announces are checked by
    Fit_Status alone.
    """
    import itertools

    from server.scheduler.queue import claim_eligible

    engine, queue, _ = env
    catalog = {None: "m-none", "available": "m-available", "pending_approval": "m-pending"}
    with engine.begin() as conn:
        for state, model in catalog.items():
            if state is not None:
                conn.execute(
                    text('INSERT INTO "pleiades"."models" (model, state, updated_by) VALUES (:m, :s, \'test\')'),
                    {"m": model, "s": state},
                )

    owners = [(None, "shared"), (None, "private"), (A, "shared"), (A, "private")]
    fits = ["fits", "too_large", "unknown_vram", "offloaded"]
    checked = claimed = 0
    for (owner, sharing), fit, catalog_state, own_gpu, email, excluded in itertools.product(
        owners, fits, catalog, (False, True), (A, GUEST), (False, True)
    ):
        model = catalog[catalog_state]
        job_model = OWN_GPU + model if own_gpu else model
        add_worker(engine, "w", {model: 1})
        with engine.begin() as conn:
            conn.execute(
                text('UPDATE "pleiades"."workers" SET owner_user_id = CAST(:o AS uuid), sharing = :s WHERE id = \'w\''),
                {"o": owner, "s": sharing},
            )
            conn.execute(text('UPDATE "pleiades"."worker_models" SET fit_status = :f WHERE worker_id = \'w\''), {"f": fit})
        enqueue(queue, "j", model=job_model, **{})
        with engine.begin() as conn:
            conn.execute(
                text('UPDATE "pleiades"."jobs" SET email = :e, excluded_workers = :x WHERE id = \'j\''),
                {"e": email, "x": ["w"] if excluded else []},
            )
            assert conn.execute(text('SELECT count(*) FROM "pleiades"."worker_allocations"')).scalar_one() == 0

        expected = claim_eligible(
            job_model=job_model,
            job_user_id=email,
            owner_user_id=owner,
            sharing=sharing,
            fit_status=fit,
            catalog_state=catalog_state,
            worker_id="w",
            excluded_workers=["w"] if excluded else [],
        )
        got = claim(queue, "w") is not None
        label = (owner, sharing, fit, catalog_state, job_model, email, excluded)
        assert got == expected, label
        checked += 1
        claimed += got
        with engine.begin() as conn:
            conn.execute(text('DELETE FROM "pleiades"."jobs" WHERE id = \'j\''))
            conn.execute(text('DELETE FROM "pleiades"."workers" WHERE id = \'w\''))
    assert checked == 384 and 0 < claimed < checked


def test_an_unmanaged_worker_serves_only_the_models_that_fit(env):
    engine, queue, _ = env
    add_worker(engine, "free", {"fits-model": 1, "big-model": 1})
    with engine.begin() as conn:
        conn.execute(text("UPDATE \"pleiades\".\"worker_models\" SET fit_status = 'too_large' WHERE model = 'big-model'"))
        assert conn.execute(text('SELECT count(*) FROM "pleiades"."worker_allocations"')).scalar_one() == 0
    enqueue(queue, "big", model="big-model")
    assert claim(queue, "free") is None
    enqueue(queue, "ok", model="fits-model")
    assert claim(queue, "free").id == "ok"
    assert claim(queue, "free") is None
    assert job_state(engine, "big").state == "queued"


# -- model_offloaded retry --


def test_a_model_offloaded_job_is_requeued_and_goes_to_another_worker(env):
    engine, queue, clock = env
    add_worker(engine, "w1", {"m1": 1})
    add_worker(engine, "w2", {"m1": 1})
    enqueue(queue, "j1")
    assert claim(queue, "w1").id == "j1"
    assert asyncio.run(queue.mark_running("j1", "w1")) is True

    assert asyncio.run(queue.fail("j1", "w1", "model_offloaded")) == "queued"
    with engine.begin() as conn:
        row = conn.execute(
            text(
                'SELECT state, attempt, worker_id, error_code, not_before, excluded_workers FROM "pleiades"."jobs" '
                "WHERE id = 'j1'"
            )
        ).one()
    assert (row.state, row.attempt, row.worker_id, row.error_code) == ("queued", 1, None, "model_offloaded")
    assert list(row.excluded_workers) == ["w1"]
    assert row.not_before == clock.now + timedelta(seconds=10)

    clock.now += timedelta(seconds=10)
    assert claim(queue, "w1") is None  # the reporting worker never gets the job again
    job = claim(queue, "w2")
    assert job.id == "j1" and job.attempt == 1

    # Another worker reports it too: both are excluded and nobody takes the job.
    assert asyncio.run(queue.fail("j1", "w2", "model_offloaded")) == "queued"
    with engine.begin() as conn:
        excluded = conn.execute(text("SELECT excluded_workers FROM \"pleiades\".\"jobs\" WHERE id = 'j1'")).scalar_one()
    assert sorted(excluded) == ["w1", "w2"]
    clock.now += timedelta(seconds=60)
    assert claim(queue, "w1") is None and claim(queue, "w2") is None


def test_other_retryable_errors_do_not_exclude_the_worker(env):
    engine, queue, clock = env
    add_worker(engine, "w1", {"m1": 1})
    enqueue(queue, "j1")
    assert claim(queue, "w1").id == "j1"
    assert asyncio.run(queue.fail("j1", "w1", "runtime_unavailable")) == "queued"
    with engine.begin() as conn:
        excluded = conn.execute(text("SELECT excluded_workers FROM \"pleiades\".\"jobs\" WHERE id = 'j1'")).scalar_one()
    assert list(excluded) == []
    clock.now += timedelta(seconds=10)
    assert claim(queue, "w1").id == "j1"
