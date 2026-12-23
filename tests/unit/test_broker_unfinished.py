"""``JobBroker.submit`` reports what a request had received when it ends before the job finished."""
from __future__ import annotations

import asyncio
from typing import Any, Optional

import pytest

from server.provider.broker import JobBroker, JobFailed, Unfinished
from server.scheduler.queue import Job, JobStatus, PreemptionSnapshot
from server.workers import protocol as proto
from server.workers.protocol import JobEvent


class _Queue:
    lease_seconds = 30.0

    def __init__(self) -> None:
        self.jobs: dict[str, Job] = {}
        self.claimed: set[str] = set()
        self.cancelled: list[str] = []

    async def enqueue(self, job_id, email, model, payload=None, *, priority=0, stream=False, **_: Any) -> None:
        self.jobs[job_id] = Job(job_id, email, model, priority, 0, stream, dict(payload or {}))

    async def claim_next(self, worker_id: str, capacity: int) -> Optional[Job]:
        for job_id, job in self.jobs.items():
            if job_id not in self.claimed:
                self.claimed.add(job_id)
                return job
        return None

    async def mark_running(self, job_id, worker_id) -> bool:
        return True

    async def renew_lease(self, job_id, worker_id) -> bool:
        return True

    async def complete(self, job_id, worker_id, finish_reason, usage) -> bool:
        return True

    async def cancel(self, job_id: str) -> Optional[str]:
        self.cancelled.append(job_id)
        return None

    async def status(self, job_id: str) -> Optional[JobStatus]:
        return JobStatus("running", "w1", None)

    async def preemption_snapshot(self, capacities) -> PreemptionSnapshot:
        return PreemptionSnapshot((), (), ())

    async def save_checkpoint(self, *args) -> None:
        return None

    async def load_checkpoint(self, job_id):
        return None

    async def purge_checkpoints(self, job_id: str) -> None:
        return None


class _Hub:
    """Plays a worker that sends the scripted chunks and then stays silent (or finishes)."""

    def __init__(self, chunks: list[str], connected: bool = True, finish: bool = False) -> None:
        self.chunks, self._connected, self.finish = chunks, connected, finish
        self.listener = None
        self.tasks: list[asyncio.Task] = []

    def add_job_listener(self, listener) -> None:
        self.listener = listener

    def connected(self) -> list[str]:
        return ["w1"] if self._connected else []

    def capacity(self, worker_id: str) -> int:
        return 4

    async def send(self, worker_id: str, message: dict[str, Any]) -> bool:
        if message["type"] == proto.ASSIGN:
            self.tasks.append(asyncio.ensure_future(self._play(message["job_id"])))
        return True

    async def _play(self, job_id: str) -> None:
        for seq, delta in enumerate(self.chunks):
            await self.listener(JobEvent(proto.CHUNK, "w1", job_id, {"seq": seq, "delta": delta, "reasoning_delta": ""}))
        if self.finish:
            done = {"finish_reason": "stop", "usage": {"prompt_tokens": 1, "completion_tokens": 1}}
            await self.listener(JobEvent(proto.DONE, "w1", job_id, done))


async def _drive(hub: _Hub, *, stop_after: Optional[int], job_timeout: float = 5.0):
    """Consume ``stop_after`` pieces (``None``: all) and return the callback reports and the error, if any."""
    reports: list[Unfinished] = []

    async def on_unfinished(gone: Unfinished) -> None:
        reports.append(gone)

    queue = _Queue()
    broker = JobBroker(queue, hub, job_timeout=job_timeout, poll_interval=0.02, dispatch_interval=0.01)  # type: ignore[arg-type]
    runner = asyncio.ensure_future(broker.run())
    pieces = broker.submit("u", "m", {}, stream=True, on_unfinished=on_unfinished)
    error = None
    try:
        seen = 0
        async for _ in pieces:
            seen += 1
            if stop_after is not None and seen >= stop_after:
                break
    except JobFailed as exc:
        error = exc
    finally:
        await pieces.aclose()  # type: ignore[attr-defined]
        runner.cancel()
        await asyncio.gather(runner, *hub.tasks, return_exceptions=True)
    return reports, error, queue


def test_client_closing_after_output_reports_the_received_bytes_once():
    reports, error, queue = asyncio.run(_drive(_Hub(["ab", "çd"]), stop_after=2))
    assert error is None and len(queue.cancelled) == 1
    assert reports == [Unfinished(chunks=2, text_bytes=5, worker_id="w1")]


def test_timeout_after_output_reports_the_chunks_and_the_error():
    reports, error, _ = asyncio.run(_drive(_Hub(["abc"]), stop_after=None, job_timeout=0.3))
    assert error is not None and error.code == "job_timed_out"
    assert reports == [Unfinished(chunks=1, text_bytes=3, worker_id="w1")]


def test_timeout_without_output_reports_zero_chunks():
    reports, error, _ = asyncio.run(_drive(_Hub([], connected=False), stop_after=None, job_timeout=0.2))
    assert error is not None and error.code == "job_timed_out"
    assert [r.chunks for r in reports] == [0]


def test_a_finished_job_reports_nothing_and_is_not_cancelled():
    reports, error, queue = asyncio.run(_drive(_Hub(["x"], finish=True), stop_after=None))
    assert error is None and reports == [] and queue.cancelled == []


def test_a_failing_callback_does_not_break_the_request_end():
    async def scenario():
        async def boom(gone: Unfinished) -> None:
            raise RuntimeError("database down")

        broker = JobBroker(_Queue(), _Hub([], connected=False), job_timeout=0.2, poll_interval=0.02)  # type: ignore[arg-type]
        with pytest.raises(JobFailed):
            async for _ in broker.submit("u", "m", {}, stream=False, on_unfinished=boom):
                pass

    asyncio.run(scenario())
