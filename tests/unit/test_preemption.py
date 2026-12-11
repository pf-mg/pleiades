"""Choosing the job to interrupt (Requirement 14.1)."""

from datetime import datetime, timedelta, timezone

from server.scheduler.preemption import RunningJob, WaitingJob, WorkerLoad, plan_preemptions, select_victim
from server.scheduler.queue import LOW_PRIORITY, NORMAL_PRIORITY

T0 = datetime(2030, 1, 1, tzinfo=timezone.utc)


def worker(worker_id="w1", capacity=1, running=None, limits=None):
    return WorkerLoad(worker_id, capacity, limits or {"m": 1}, running if running is not None else {"m": 1})


def job(job_id, worker_id="w1", model="m", priority=LOW_PRIORITY, minutes=0):
    return RunningJob(job_id, worker_id, model, priority, T0 + timedelta(minutes=minutes))


def test_a_free_slot_means_no_victim():
    assert select_victim("m", [worker(capacity=2, limits={"m": 2})], [job("a")]) is None


def test_only_over_quota_jobs_are_interrupted():
    assert select_victim("m", [worker()], [job("a", priority=NORMAL_PRIORITY)]) is None
    assert select_victim("m", [worker()], [job("a")]).job_id == "a"


def test_the_job_that_started_last_is_the_victim():
    loads = [worker("w1"), worker("w2")]
    victim = select_victim("m", loads, [job("old", "w1", minutes=1), job("new", "w2", minutes=9)])
    assert victim.job_id == "new"


def test_a_victim_of_another_worker_that_does_not_serve_the_model_is_not_taken():
    loads = [worker("w1"), worker("w2", limits={"other": 1}, running={"other": 1})]
    assert select_victim("m", loads, [job("a", "w2", model="other")]) is None


def test_freeing_a_slot_of_another_model_helps_only_when_the_model_limit_allows_it():
    load = worker(capacity=2, running={"other": 1, "m": 1}, limits={"m": 1, "other": 1})
    assert select_victim("m", [load], [job("o", model="other")]) is None
    assert select_victim("m", [load], [job("o", model="other"), job("x", model="m")]).job_id == "x"


def test_one_victim_per_waiting_job_and_slots_already_freed_are_counted():
    loads = [worker("w1"), worker("w2")]
    running = [job("a", "w1"), job("b", "w2", minutes=1)]
    waiting = [WaitingJob("p1", "m"), WaitingJob("p2", "m")]
    assert {v.job_id for v in plan_preemptions(waiting, loads, running)} == {"a", "b"}
    assert [v.job_id for v in plan_preemptions(waiting, loads, running, preempting={"a"})] == ["b"]
    assert plan_preemptions(waiting[:1], loads, running, preempting={"a"}) == []


# -- personal workers (Requirements 28.5 and 28.6) --


def personal(worker_id="mine", owner="owner", private=False, **kwargs):
    base = worker(worker_id, **kwargs)
    return WorkerLoad(base.worker_id, base.capacity, base.limits, base.running, owner, private)


def test_the_owner_is_never_the_victim_on_the_own_worker():
    loads = [personal()]
    own_job = RunningJob("own", "mine", "m", LOW_PRIORITY, T0, "Owner")
    assert select_victim("m", loads, [own_job], "other", False) is None
    stranger = RunningJob("stranger", "mine", "m", LOW_PRIORITY, T0, "stranger")
    assert select_victim("m", loads, [own_job, stranger], "owner", True).job_id == "stranger"


def test_an_own_gpu_job_runs_only_on_the_worker_of_its_owner():
    loads = [worker("farm"), personal("mine", owner="a"), personal("theirs", owner="b")]
    running = [job("farm-job", "farm", minutes=9), job("theirs-job", "theirs", minutes=5)]
    waiting = WaitingJob("w", "m", "a", True)
    # The farm and the worker of another person are full, but neither may take an own-GPU job.
    assert plan_preemptions([waiting], loads[::2], running) == []
    # The worker of the owner has a free slot: nothing to interrupt.
    free = personal("mine", owner="a", capacity=2, limits={"m": 2})
    assert plan_preemptions([waiting], [loads[0], free, loads[2]], running) == []


def test_the_owner_takes_a_slot_from_another_user_on_a_shared_worker():
    loads = [personal("mine", owner="a")]
    running = [RunningJob("guest", "mine", "m", LOW_PRIORITY, T0, "guest")]
    victims = plan_preemptions([WaitingJob("w", "m", "a", True)], loads, running)
    assert [v.job_id for v in victims] == ["guest"]


def test_a_private_worker_serves_only_its_owner():
    loads = [personal("mine", owner="a", private=True)]
    running = [job("busy", "mine")]
    assert plan_preemptions([WaitingJob("w", "m", "guest")], loads, running) == []
    assert [v.job_id for v in plan_preemptions([WaitingJob("w", "m", "a")], loads, running)] == ["busy"]
