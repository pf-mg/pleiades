"""A chunk and a disconnect that arrive while the poll reads the job row must not hide the chunk."""

from __future__ import annotations

import asyncio

from server.provider.broker import Delta, JobBroker, JobFailed, _Live
from server.scheduler.queue import JobStatus
from server.workers import protocol as proto
from server.workers.protocol import JobEvent


class _Hub:
    def add_job_listener(self, listener) -> None:
        pass


class _Queue:
    lease_seconds = 30.0

    def __init__(self) -> None:
        self.live: _Live | None = None
        self.inject_chunk = True

    async def status(self, job_id: str):
        # While the row is read, the worker sends a chunk and then drops: the row comes back as queued.
        if self.inject_chunk:
            event = JobEvent(proto.CHUNK, "w1", job_id, {"seq": 0, "delta": "partial", "reasoning_delta": ""})
            self.live.events.put_nowait(event)
        return JobStatus("queued", None, "worker_lost")


def test_chunk_that_arrives_during_the_poll_is_delivered_before_the_loss_is_seen() -> None:
    async def scenario() -> None:
        queue = _Queue()
        broker = JobBroker(queue, _Hub(), job_timeout=5, poll_interval=0.05)
        live = _Live("job-1")
        live.worker_id = "w1"
        queue.live = live

        await broker._check_status(live)  # the chunk is pending: the job must not be released
        assert live.worker_id == "w1"
        assert broker._consume(live, live.events.get_nowait()) == Delta("partial", "")

        live.delivered = True
        queue.inject_chunk = False
        try:
            await broker._check_status(live)
        except JobFailed as exc:
            assert exc.code == "worker_lost"
        else:
            raise AssertionError("the loss after output must fail the request")

    asyncio.run(scenario())
