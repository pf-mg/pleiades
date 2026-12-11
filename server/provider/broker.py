"""Connects the provider, the job queue and the worker hub (Requirements 6.1, 7.8, 8.1 to 8.6).

``JobBroker.submit`` is what the ``pleiades`` provider calls for one chat request. It puts the job in the
queue, waits for a worker and yields what the worker generates. The same object is the dispatcher: ``run``
hands queued jobs to the connected workers that have a free slot, and the hub listener routes the events
of a job (``chunk``, ``done``, ``error``) to the request that waits for it.

Rules that keep a request correct:

* An event is used only when it comes from the worker that holds the job. A worker that lost the job
  (requeued after a disconnect or an expired lease) cannot write to it any more.
* ``error`` goes through ``queue.fail``, which applies the retry schedule. A job that goes back to the queue
  before any output reached the client is simply waited for again. After output was sent the client cannot
  take the text again from the start, so the job is cancelled and the request fails. Resuming from a
  checkpoint belongs to the preemption task.
* When the request ends for any reason before the job finished (client closed the connection, timeout), the
  job is cancelled and the worker receives ``cancel``.

The module does not import the gateway, so it can be tested alone. One process runs the hub and the broker.
"""

from __future__ import annotations

import asyncio
import logging
import os
import time
import uuid
from dataclasses import dataclass, field
from typing import Any, AsyncIterator, Mapping, Optional, Protocol

from server.scheduler import retry
from server.scheduler.queue import Job, JobStatus
from server.workers import protocol as proto
from server.workers.hub import WorkerHub
from server.workers.protocol import JobEvent

logger = logging.getLogger(__name__)

DEFAULT_JOB_TIMEOUT_SECONDS = 600.0
DEFAULT_POLL_SECONDS = 2.0
DEFAULT_DISPATCH_SECONDS = 0.5

HTTP_STATUS_BY_CODE: Mapping[str, int] = {
    "invalid_request": 400,
    "context_length_exceeded": 400,
    "content_policy": 400,
    "model_not_found": 404,
    "timeout": 504,
}


class JobQueue(Protocol):
    lease_seconds: float

    async def enqueue(
        self,
        job_id: str,
        email: str,
        model: str,
        payload: Optional[Mapping[str, Any]] = None,
        *,
        priority: int = 0,
        stream: bool = False,
    ) -> None: ...

    async def claim_next(self, worker_id: str, capacity: int) -> Optional[Job]: ...

    async def mark_running(self, job_id: str, worker_id: str) -> bool: ...

    async def renew_lease(self, job_id: str, worker_id: str) -> bool: ...

    async def fail(self, job_id: str, worker_id: str, error_code: str, retryable: bool = False) -> Optional[str]: ...

    async def complete(self, job_id: str, worker_id: str, finish_reason: str, usage: Mapping[str, int]) -> bool: ...

    async def cancel(self, job_id: str) -> Optional[str]: ...

    async def status(self, job_id: str) -> Optional[JobStatus]: ...


class JobFailed(Exception):
    """The job ended without an answer. ``status_code`` is what the client receives."""

    def __init__(self, code: str, message: str, status_code: int, retry_after: Optional[int] = None) -> None:
        super().__init__(message)
        self.code = code
        self.message = message
        self.status_code = status_code
        self.retry_after = retry_after


@dataclass(frozen=True)
class Delta:
    text: str
    reasoning: str


@dataclass(frozen=True)
class Finished:
    finish_reason: str
    prompt_tokens: int
    completion_tokens: int
    worker_id: Optional[str] = None


@dataclass
class _Live:
    job_id: str
    events: "asyncio.Queue[JobEvent]" = field(default_factory=asyncio.Queue)
    worker_id: Optional[str] = None
    next_seq: int = 0
    delivered: bool = False
    started: bool = False
    last_renewed: float = field(default_factory=time.monotonic)


def job_timeout_seconds(env: Optional[Mapping[str, str]] = None) -> float:
    env = os.environ if env is None else env
    try:
        return max(1.0, float(env.get("PLEIADES_JOB_TIMEOUT_SECONDS") or DEFAULT_JOB_TIMEOUT_SECONDS))
    except ValueError:
        return DEFAULT_JOB_TIMEOUT_SECONDS


def failure_for(code: str, state: str) -> JobFailed:
    if state == retry.STATE_EXCEEDED:
        return JobFailed("max_retries_exceeded", "The job failed after all retries.", 503)
    return JobFailed(code, f"The worker could not complete the job ({code}).", HTTP_STATUS_BY_CODE.get(code, 502))


class JobBroker:
    def __init__(
        self,
        queue: JobQueue,
        hub: WorkerHub,
        *,
        job_timeout: float = DEFAULT_JOB_TIMEOUT_SECONDS,
        poll_interval: float = DEFAULT_POLL_SECONDS,
        dispatch_interval: float = DEFAULT_DISPATCH_SECONDS,
    ) -> None:
        self._queue = queue
        self._hub = hub
        self._job_timeout = job_timeout
        self._poll_interval = poll_interval
        self._dispatch_interval = dispatch_interval
        self._live: dict[str, _Live] = {}
        self._wake = asyncio.Event()
        hub.add_job_listener(self._on_event)

    # -- request side --

    async def submit(
        self,
        email: str,
        model: str,
        payload: Mapping[str, Any],
        *,
        stream: bool,
        priority: int = 0,
        wait_seconds: Optional[float] = None,
        retry_after: Optional[int] = None,
    ) -> AsyncIterator[Delta | Finished]:
        """``wait_seconds`` limits how long an over-quota job may wait for its first worker (Requirement 13.5)."""
        job_id = f"job-{uuid.uuid4().hex}"
        live = _Live(job_id)
        self._live[job_id] = live
        finished = False
        try:
            await self._queue.enqueue(job_id, email, model, payload, priority=priority, stream=stream)
            self._wake.set()
            started_at = time.monotonic()
            deadline = started_at + self._job_timeout
            wait_deadline = None if wait_seconds is None else started_at + wait_seconds
            while True:
                now = time.monotonic()
                remaining = deadline - now
                if remaining <= 0:
                    raise JobFailed("timeout", "The job did not finish in time.", 504)
                wait_left = remaining
                if wait_deadline is not None and not live.started:
                    wait_left = wait_deadline - now
                    if wait_left <= 0:
                        raise JobFailed(
                            "quota_wait_timeout", "No worker became free for a request over the quota.", 429, retry_after
                        )
                try:
                    event = await asyncio.wait_for(live.events.get(), min(self._poll_interval, remaining, wait_left))
                except asyncio.TimeoutError:
                    await self._check_status(live)
                    continue
                result = self._consume(live, event)
                if result is None:
                    continue
                yield result
                if isinstance(result, Finished):
                    finished = True
                    return
                live.delivered = True
        finally:
            del self._live[job_id]
            if not finished:
                await asyncio.shield(self._cancel(job_id))

    def _consume(self, live: _Live, event: JobEvent) -> Optional[Delta | Finished]:
        if event.type == proto.CHUNK:
            seq = event.data["seq"]
            if seq < live.next_seq:
                return None
            live.next_seq = seq + 1
            return Delta(event.data["delta"], event.data["reasoning_delta"])
        if event.type == proto.DONE:
            usage = event.data["usage"]
            return Finished(event.data["finish_reason"], usage["prompt_tokens"], usage["completion_tokens"], event.worker_id)
        raise failure_for(event.data["code"], event.data["state"])

    async def _check_status(self, live: _Live) -> None:
        """Poll the job row. It catches what no worker message reports: a lost worker or an expired lease."""
        status = await self._queue.status(live.job_id)
        if not live.events.empty():
            # An event arrived while the row was being read (a chunk followed by a disconnect). The row may
            # already show the effect of a later message, so handle the events first and poll again.
            return
        if status is None:
            raise JobFailed("job_lost", "The job disappeared from the queue.", 502)
        if status.state in ("failed", "max_retries_exceeded", "cancelled", "done"):
            raise failure_for(status.error_code or "job_lost", status.state)
        if status.state == "queued" and live.worker_id is not None:
            self._released(live, status.error_code or retry.WORKER_LOST)

    def _released(self, live: _Live, code: str) -> None:
        """The job is back in the queue. Wait for another worker, unless the client already has output."""
        if live.delivered:
            raise JobFailed(code, "The worker was lost after the answer started.", 502)
        live.worker_id = None
        live.next_seq = 0

    async def _cancel(self, job_id: str) -> None:
        try:
            worker_id = await self._queue.cancel(job_id)
            if worker_id is not None:
                await self._hub.send(worker_id, {"type": proto.CANCEL, "job_id": job_id})
        except Exception:  # noqa: BLE001 - the request is already ending
            logger.exception("job %s could not be cancelled", job_id)

    # -- worker side --

    async def _on_event(self, event: JobEvent) -> None:
        live = self._live.get(event.job_id)
        if live is None or live.worker_id != event.worker_id:
            return
        if event.type == proto.CHUNK:
            await self._renew(live)
            live.events.put_nowait(event)
        elif event.type == proto.DONE:
            usage = event.data["usage"]
            if await self._queue.complete(event.job_id, event.worker_id, event.data["finish_reason"], usage):
                live.events.put_nowait(event)
        elif event.type == proto.ERROR:
            await self._on_error(live, event)
        else:
            logger.debug("job %s: %s is not handled yet", event.job_id, event.type)

    async def _on_error(self, live: _Live, event: JobEvent) -> None:
        code = event.data["code"]
        state = await self._queue.fail(live.job_id, event.worker_id, code, event.data["retryable"])
        if state is None:
            return
        if state == retry.STATE_QUEUED:
            if live.delivered:
                live.events.put_nowait(JobEvent(proto.ERROR, event.worker_id, live.job_id, {"code": code, "state": "failed"}))
            else:
                live.worker_id = None
                live.next_seq = 0
            return
        live.events.put_nowait(JobEvent(proto.ERROR, event.worker_id, live.job_id, {"code": code, "state": state}))

    async def _renew(self, live: _Live) -> None:
        now = time.monotonic()
        if now - live.last_renewed < self._queue.lease_seconds / 3 or live.worker_id is None:
            return
        live.last_renewed = now
        await self._queue.renew_lease(live.job_id, live.worker_id)

    # -- dispatcher --

    async def dispatch_once(self) -> int:
        """Give queued jobs to the connected workers with a free slot. Returns how many were assigned."""
        assigned = 0
        for worker_id in self._hub.connected():
            while (job := await self._queue.claim_next(worker_id, self._hub.capacity(worker_id))) is not None:
                await self._assign(job, worker_id)
                assigned += 1
        return assigned

    async def _assign(self, job: Job, worker_id: str) -> None:
        live = self._live.get(job.id)
        if live is None:
            await self._queue.cancel(job.id)
            return
        live.worker_id, live.next_seq, live.last_renewed = worker_id, 0, time.monotonic()
        live.started = True
        await self._queue.mark_running(job.id, worker_id)
        payload = job.payload or {}
        message = {
            "type": proto.ASSIGN,
            "job_id": job.id,
            "model": job.model,
            "messages": payload.get("messages", []),
            "params": payload.get("params", {}),
            "stream": job.stream,
            "attempt": job.attempt,
            "lease_seconds": self._queue.lease_seconds,
        }
        if await self._hub.send(worker_id, message):
            return
        live.worker_id = None
        await self._queue.fail(job.id, worker_id, retry.WORKER_LOST)

    async def run(self) -> None:
        """Dispatch until cancelled. A new job wakes the loop at once, otherwise it runs every interval."""
        while True:
            try:
                await self.dispatch_once()
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001
                logger.exception("dispatch failed")
            try:
                await asyncio.wait_for(self._wake.wait(), self._dispatch_interval)
            except asyncio.TimeoutError:
                pass
            self._wake.clear()


_active: Optional[JobBroker] = None


def set_active_broker(broker: Optional[JobBroker]) -> None:
    """The broker the provider uses.

    It lives here and not in the provider module because the gateway loads the provider file again by path
    (``get_instance_fn`` with the config file path), which gives a second copy of that module.
    """
    global _active
    _active = broker


def active_broker() -> Optional[JobBroker]:
    return _active


__all__ = [
    "Delta",
    "Finished",
    "JobBroker",
    "JobFailed",
    "active_broker",
    "job_timeout_seconds",
    "set_active_broker",
]
