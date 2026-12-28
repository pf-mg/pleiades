"""``minha-gpu/<model>`` requests: no worker of the owner, no job and no diversion."""

from __future__ import annotations

import asyncio

import pytest

from server.provider.broker import JobBroker, JobFailed
from server.scheduler.queue import OWNER_PRIORITY, JobStatus


class _Hub:
    def add_job_listener(self, listener) -> None:
        pass


class _Queue:
    lease_seconds = 30.0

    def __init__(self, available: bool, paused: bool = False) -> None:
        self.available = available
        self.paused = paused
        self.enqueued: list[tuple[str, str, int]] = []
        self.checks: list[tuple[str, str]] = []

    async def own_worker_available(self, email: str, model: str) -> bool:
        self.checks.append((email, model))
        return self.available

    async def own_worker_paused(self, email: str, model: str) -> bool:
        return self.paused

    async def enqueue(self, job_id, email, model, payload=None, *, priority=0, stream=False) -> None:
        self.enqueued.append((email, model, priority))

    async def status(self, job_id: str):
        # The worker of the owner disappears while the job waits.
        self.available = False
        return JobStatus("queued", None, None)

    async def cancel(self, job_id: str):
        return None


def _first(broker: JobBroker, email: str, model: str, **kwargs):
    async def run():
        async for piece in broker.submit(email, model, {}, stream=False, **kwargs):
            return piece

    return asyncio.run(run())


def test_without_a_worker_of_the_owner_no_job_is_created() -> None:
    queue = _Queue(available=False)
    broker = JobBroker(queue, _Hub(), job_timeout=5, poll_interval=0.05)
    with pytest.raises(JobFailed) as raised:
        _first(broker, "a", "minha-gpu/m1")
    assert (raised.value.code, raised.value.status_code) == ("own_worker_unavailable", 503)
    assert queue.enqueued == [] and queue.checks == [("a", "minha-gpu/m1")]


def test_a_paused_worker_of_the_owner_answers_own_worker_paused_and_creates_no_job() -> None:
    queue = _Queue(available=False, paused=True)
    broker = JobBroker(queue, _Hub(), job_timeout=5, poll_interval=0.05)
    with pytest.raises(JobFailed) as raised:
        _first(broker, "a", "minha-gpu/m1")
    assert (raised.value.code, raised.value.status_code) == ("own_worker_paused", 503)
    assert queue.enqueued == []


def test_a_request_for_another_model_is_not_checked_against_the_own_worker_and_is_queued_while_it_is_paused() -> None:
    queue = _Queue(available=False, paused=True)
    broker = JobBroker(queue, _Hub(), job_timeout=0.2, poll_interval=0.05)
    with pytest.raises(JobFailed) as raised:
        _first(broker, "a", "model-x")
    assert raised.value.code != "own_worker_paused" and queue.checks == []
    assert queue.enqueued == [("a", "model-x", 0)]


def test_the_worker_that_goes_away_while_the_job_waits_ends_it_without_a_diversion() -> None:
    queue = _Queue(available=True)
    broker = JobBroker(queue, _Hub(), job_timeout=5, poll_interval=0.05)
    with pytest.raises(JobFailed) as raised:
        _first(broker, "a", "minha-gpu/m1")
    assert raised.value.code == "own_worker_unavailable"
    # The job entered the queue as an own job, with the priority of the owner and the prefix that pins it.
    assert queue.enqueued == [("a", "minha-gpu/m1", OWNER_PRIORITY)]


def test_the_owner_priority_is_not_lowered_by_a_low_priority_decision() -> None:
    queue = _Queue(available=True)
    broker = JobBroker(queue, _Hub(), job_timeout=5, poll_interval=0.05)
    with pytest.raises(JobFailed):
        _first(broker, "a", "minha-gpu/m1", priority=10)
    assert queue.enqueued[0][2] == OWNER_PRIORITY
