"""Connects the provider, the job queue and the worker hub.

``JobBroker.submit`` is what the ``pleiades`` provider calls for one chat request. It puts the job in the
queue, waits for a worker and yields what the worker generates. The same object is the dispatcher: ``run``
hands queued jobs to the connected workers that have a free slot, and the hub listener routes the events
of a job (``chunk``, ``done``, ``error``) to the request that waits for it.

Rules that keep a request correct:

* An event is used only when it comes from the worker that holds the job. A worker that lost the job
  (requeued after a disconnect or an expired lease) cannot write to it any more.
* ``error`` goes through ``queue.fail``, which applies the retry schedule.
* Every accepted ``chunk`` is also kept as a checkpoint (in memory at once, in ``job_checkpoints`` about once a
  second and always before the job leaves a worker). A job that goes back to the queue after output was sent,
  because of an error, a lost worker, an expired lease or a preemption, is assigned again with ``resume``: the text
  already generated and the sequence number to continue from. The client keeps its connection and receives only
  the new text. Chunks with a ``seq`` already accepted are discarded.
* Preemption: ``preempt_once`` finds the jobs of people inside the quota that wait with every
  worker slot of their model busy, and asks the worker of an over-quota job to stop with ``preempt``. The worker
  answers ``preempted``, the job goes back to the queue with its priority and is resumed when a slot is free.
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
from typing import Any, AsyncIterator, Awaitable, Callable, Mapping, Optional, Protocol

from server.audit import AuditEvent, AuditSink, log_sink
from server.scheduler import retry
from server.scheduler.preemption import plan_preemptions
from server.scheduler.queue import (
    OWN_GPU_PREFIX,
    OWNER_PRIORITY,
    Checkpoint,
    Job,
    JobStatus,
    PreemptionSnapshot,
    real_model,
)
from server.workers import protocol as proto
from server.workers.hub import WorkerHub
from server.workers.protocol import JobEvent

logger = logging.getLogger(__name__)

DEFAULT_JOB_TIMEOUT_SECONDS = 600.0
DEFAULT_POLL_SECONDS = 2.0
DEFAULT_DISPATCH_SECONDS = 0.5
DEFAULT_CHECKPOINT_SECONDS = 1.0
DEFAULT_PREEMPT_TIMEOUT_SECONDS = 30.0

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
        user_id: str,
        model: str,
        payload: Optional[Mapping[str, Any]] = None,
        *,
        priority: int = 0,
        stream: bool = False,
    ) -> None: ...

    async def claim_next(self, worker_id: str, capacity: int) -> Optional[Job]: ...

    async def own_worker_available(self, user_id: str, model: str) -> bool: ...

    async def own_worker_paused(self, user_id: str, model: str) -> bool: ...

    async def mark_running(self, job_id: str, worker_id: str) -> bool: ...

    async def renew_lease(self, job_id: str, worker_id: str) -> bool: ...

    async def fail(self, job_id: str, worker_id: str, error_code: str, retryable: bool = False) -> Optional[str]: ...

    async def complete(self, job_id: str, worker_id: str, finish_reason: str, usage: Mapping[str, int]) -> bool: ...

    async def cancel(self, job_id: str) -> Optional[str]: ...

    async def status(self, job_id: str) -> Optional[JobStatus]: ...

    async def preemption_snapshot(self, capacities: Mapping[str, int]) -> PreemptionSnapshot: ...

    async def preempt(self, job_id: str, worker_id: str) -> bool: ...

    async def save_checkpoint(self, job_id: str, seq: int, text_: str, reasoning: str) -> None: ...

    async def load_checkpoint(self, job_id: str) -> Optional[Checkpoint]: ...

    async def purge_checkpoints(self, job_id: str) -> None: ...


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
    tool_calls: tuple[dict[str, Any], ...] = ()


@dataclass(frozen=True)
class Finished:
    finish_reason: str
    prompt_tokens: int
    completion_tokens: int
    worker_id: Optional[str] = None
    text_bytes: int = 0
    reasoning_bytes: int = 0
    backend_instance_id: Optional[str] = None


@dataclass(frozen=True)
class Unfinished:
    """What a request had received when it ended without a ``Finished`` (client closed, timeout, failure).

    ``chunks`` and ``text_bytes`` count the output the gateway accepted for the whole request, resumed runs included.
    The caller releases its quota reservation when ``chunks`` is zero and charges a partial amount otherwise.
    """

    chunks: int
    text_bytes: int
    worker_id: Optional[str] = None
    backend_instance_id: Optional[str] = None


OnUnfinished = Callable[[Unfinished], Awaitable[None]]


@dataclass
class _Live:
    job_id: str
    events: "asyncio.Queue[JobEvent]" = field(default_factory=asyncio.Queue)
    worker_id: Optional[str] = None
    started: bool = False
    last_renewed: float = field(default_factory=time.monotonic)
    accepted_seq: int = -1
    chunks: int = 0
    prior_chunks: int = 0
    text: list[str] = field(default_factory=list)
    reasoning: list[str] = field(default_factory=list)
    pending: list[tuple[int, str, str]] = field(default_factory=list)
    last_flush: float = field(default_factory=time.monotonic)
    checkpointed: bool = False
    flush_lock: asyncio.Lock = field(default_factory=asyncio.Lock)


def job_timeout_seconds(env: Optional[Mapping[str, str]] = None) -> float:
    env = os.environ if env is None else env
    try:
        return max(1.0, float(env.get("PLEIADES_JOB_TIMEOUT_SECONDS") or DEFAULT_JOB_TIMEOUT_SECONDS))
    except ValueError:
        return DEFAULT_JOB_TIMEOUT_SECONDS


def failure_for(code: str, state: str) -> JobFailed:
    if state == retry.STATE_EXCEEDED:
        return JobFailed("max_retries_exceeded", "The job failed after all retries.", 502)
    if code == "timeout":
        return JobFailed("job_timed_out", "The job did not finish in time.", 504)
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
        checkpoint_interval: float = DEFAULT_CHECKPOINT_SECONDS,
        preempt_timeout: float = DEFAULT_PREEMPT_TIMEOUT_SECONDS,
        audit: AuditSink = log_sink,
    ) -> None:
        self._audit = audit
        self._queue = queue
        self._hub = hub
        self._job_timeout = job_timeout
        self._poll_interval = poll_interval
        self._dispatch_interval = dispatch_interval
        self._checkpoint_interval = checkpoint_interval
        self._preempt_timeout = preempt_timeout
        self._preempting: dict[str, float] = {}
        self._live: dict[str, _Live] = {}
        self._wake = asyncio.Event()
        hub.add_job_listener(self._on_event)

    # -- request side --

    async def submit(
        self,
        user_id: str,
        model: str,
        payload: Mapping[str, Any],
        *,
        stream: bool,
        priority: int = 0,
        wait_seconds: Optional[float] = None,
        retry_after: Optional[int] = None,
        on_unfinished: Optional[OnUnfinished] = None,
    ) -> AsyncIterator[Delta | Finished]:
        """``user_id`` is the requester: the queue matches it with the ``owner_user_id`` of a worker.

        ``wait_seconds`` limits how long an over-quota job may wait for its first worker.

        ``on_unfinished`` runs once, after the job is cancelled, when the request ends for any reason before
        ``Finished`` (client closed, timeout, failure). It is where the quota reservation is settled or released.
        """
        own = model.startswith(OWN_GPU_PREFIX)
        if own:
            # No worker of the owner, no answer. The job is never offered to another worker.
            await self._require_own_worker(user_id, model)
            priority = min(priority, OWNER_PRIORITY)
        job_id = f"job-{uuid.uuid4().hex}"
        live = _Live(job_id)
        self._live[job_id] = live
        finished = False
        try:
            await self._queue.enqueue(job_id, user_id, model, payload, priority=priority, stream=stream)
            self._wake.set()
            started_at = time.monotonic()
            deadline = started_at + self._job_timeout
            wait_deadline = None if wait_seconds is None else started_at + wait_seconds
            while True:
                now = time.monotonic()
                remaining = deadline - now
                if remaining <= 0:
                    raise JobFailed("job_timed_out", "The job did not finish in time.", 504)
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
                    await self._keep_lease(live)
                    await self._check_status(live)
                    if own and not live.started:
                        await self._require_own_worker(user_id, model)
                    continue
                result = self._consume(live, event)
                if result is None:
                    continue
                # Set before the yield: the consumer closes the generator right after the last piece.
                finished = isinstance(result, Finished)
                yield result
                if finished:
                    return
        finally:
            del self._live[job_id]
            self._preempting.pop(job_id, None)
            if not finished:
                await asyncio.shield(self._cancel(job_id))
                await asyncio.shield(self._unfinished(live, on_unfinished))
            if live.checkpointed:
                await asyncio.shield(self._purge(job_id))

    async def _require_own_worker(self, user_id: str, model: str) -> None:
        if await self._queue.own_worker_available(user_id, model):
            return
        if await self._queue.own_worker_paused(user_id, model):
            raise JobFailed("own_worker_paused", "Your own worker is paused.", 503)
        raise JobFailed("own_worker_unavailable", "Your own worker is not available for this model.", 503)

    def _consume(self, live: _Live, event: JobEvent) -> Optional[Delta | Finished]:
        if event.type == proto.CHUNK:
            return Delta(event.data["delta"], event.data["reasoning_delta"], tuple(event.data.get("tool_calls") or ()))
        if event.type == proto.DONE:
            usage = event.data["usage"]
            return Finished(
                event.data["finish_reason"],
                usage["prompt_tokens"],
                usage["completion_tokens"],
                event.worker_id,
                sum(len(part.encode("utf-8")) for part in live.text),
                sum(len(part.encode("utf-8")) for part in live.reasoning),
            )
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
            # Back in the queue (worker lost, lease expired): the next assignment resumes from the checkpoint.
            live.worker_id = None
            await self._flush(live)

    async def _purge(self, job_id: str) -> None:
        try:
            await self._queue.purge_checkpoints(job_id)
        except Exception:  # noqa: BLE001 - the request is already ending
            logger.exception("job %s checkpoints could not be removed", job_id)

    async def _flush(self, live: _Live) -> None:
        """Store the output accepted since the last checkpoint. A failure keeps it in memory for the next try."""
        async with live.flush_lock:
            if not live.pending:
                return
            batch, live.pending = live.pending, []
            try:
                await self._queue.save_checkpoint(
                    live.job_id, batch[-1][0], "".join(b[1] for b in batch), "".join(b[2] for b in batch)
                )
            except Exception:  # noqa: BLE001 - the text is still in memory, which is what a resume uses
                live.pending = batch + live.pending
                logger.exception("job %s checkpoint could not be saved", live.job_id)
                return
            live.checkpointed = True
            live.last_flush = time.monotonic()

    @staticmethod
    async def _unfinished(live: _Live, callback: Optional[OnUnfinished]) -> None:
        if callback is None:
            return
        text_bytes = sum(len(part.encode("utf-8")) for part in (*live.text, *live.reasoning))
        try:
            await callback(Unfinished(live.chunks, text_bytes, live.worker_id))
        except Exception:  # noqa: BLE001 - the request is already ending; the reservation expires by itself
            logger.exception("job %s unfinished callback failed", live.job_id)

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
            await self._discarded(event, "job_not_assigned")
            return
        if event.type == proto.CHUNK:
            await self._on_chunk(live, event)
        elif event.type == proto.DONE:
            adjusted = self._total_usage(live, event)
            if await self._queue.complete(event.job_id, event.worker_id, event.data["finish_reason"], adjusted["usage"]):
                live.events.put_nowait(JobEvent(proto.DONE, event.worker_id, event.job_id, adjusted))
            else:
                await self._discarded(event, "job_not_running")
        elif event.type == proto.ERROR:
            await self._on_error(live, event)
        elif event.type == proto.PREEMPTED:
            await self._on_preempted(live, event)

    async def _discarded(self, event: JobEvent, reason: str) -> None:
        """A worker returned the final result of a job the server no longer waits for.

        Only `done` and `error` count: they end a job. Chunks of a cancelled job are dropped without a record.
        The record names the job, the worker and the reason, never the text of the result.
        """
        if event.type not in (proto.DONE, proto.ERROR):
            return
        try:
            await self._audit(
                AuditEvent(
                    event.worker_id,
                    "job.result_discarded",
                    event.job_id,
                    "",
                    "discarded",
                    {"event": event.type, "reason": reason},
                )
            )
        except Exception:  # noqa: BLE001 - the audit must not break the worker connection
            logger.exception("discarded result of job %s could not be audited", event.job_id)
    async def _on_chunk(self, live: _Live, event: JobEvent) -> None:
        seq = event.data["seq"]
        if seq <= live.accepted_seq:
            return
        live.accepted_seq = seq
        live.chunks += 1
        live.text.append(event.data["delta"])
        live.reasoning.append(event.data["reasoning_delta"])
        live.pending.append((seq, event.data["delta"], event.data["reasoning_delta"]))
        live.events.put_nowait(event)
        await self._renew(live)
        if time.monotonic() - live.last_flush >= self._checkpoint_interval:
            await self._flush(live)

    @staticmethod
    def _total_usage(live: _Live, event: JobEvent) -> dict[str, Any]:
        """Usage of a resumed job. The resumed run read the earlier output as prompt, so it is moved back to the output."""
        usage = dict(event.data["usage"])
        if live.prior_chunks:
            usage["completion_tokens"] += live.prior_chunks
            usage["prompt_tokens"] = max(0, usage["prompt_tokens"] - live.prior_chunks)
        return {**event.data, "usage": usage}

    async def _on_error(self, live: _Live, event: JobEvent) -> None:
        code = event.data["code"]
        await self._flush(live)
        state = await self._queue.fail(live.job_id, event.worker_id, code, event.data["retryable"])
        if state is None:
            return
        if state == retry.STATE_QUEUED:
            live.worker_id = None
            return
        live.events.put_nowait(JobEvent(proto.ERROR, event.worker_id, live.job_id, {"code": code, "state": state}))

    async def _on_preempted(self, live: _Live, event: JobEvent) -> None:
        self._preempting.pop(live.job_id, None)
        await self._flush(live)
        if await self._queue.preempt(live.job_id, event.worker_id):
            live.worker_id = None
            self._wake.set()

    async def _keep_lease(self, live: _Live) -> None:
        """Renew the lease of a job whose worker is connected but has sent nothing yet.

        A worker that loads a model or reads a long prompt sends no chunk for a while, so the renewal in
        ``_on_chunk`` never runs and the lease would end although the worker is healthy. The hub already
        requeues the jobs of a worker whose heartbeat stops or whose connection ends, and the job timeout
        still bounds a worker that never answers.
        """
        if live.worker_id is not None and live.worker_id in self._hub.connected():
            await self._renew(live)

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
        live.worker_id, live.last_renewed = worker_id, time.monotonic()
        live.started = True
        await self._queue.mark_running(job.id, worker_id)
        resume = await self._resume_of(live)
        payload = job.payload or {}
        message = {
            "type": proto.ASSIGN,
            "job_id": job.id,
            "model": real_model(job.model),
            "messages": payload.get("messages", []),
            "params": payload.get("params", {}),
            "stream": job.stream,
            "attempt": job.attempt,
            "lease_seconds": self._queue.lease_seconds,
        }
        if resume is not None:
            message["resume"] = resume
        if await self._hub.send(worker_id, message):
            return
        live.worker_id = None
        await self._queue.fail(job.id, worker_id, retry.WORKER_LOST)

    async def _resume_of(self, live: _Live) -> Optional[dict[str, Any]]:
        """What a worker needs to continue the job: the output so far and the ``seq`` of its next chunk.

        The memory of the request is complete (``_on_chunk`` fills it in order). The stored checkpoint is read back
        after a flush and used when it agrees, so what the worker continues from is what is on record.
        """
        if live.accepted_seq < 0:
            return None
        live.prior_chunks = live.chunks
        text_, reasoning = "".join(live.text), "".join(live.reasoning)
        await self._flush(live)
        try:
            stored = await self._queue.load_checkpoint(live.job_id)
        except Exception:  # noqa: BLE001
            stored = None
        if stored is not None and stored.seq == live.accepted_seq:
            text_, reasoning = stored.text, stored.reasoning
        return {"text": text_, "reasoning": reasoning, "next_seq": live.accepted_seq + 1, "chunks": live.chunks}

    # -- preemption --

    async def preempt_once(self) -> int:
        """Ask the workers of over-quota jobs to stop, for inside-quota jobs that wait. Returns how many were asked."""
        now = time.monotonic()
        self._preempting = {j: t for j, t in self._preempting.items() if now - t < self._preempt_timeout and j in self._live}
        capacities = {worker_id: self._hub.capacity(worker_id) for worker_id in self._hub.connected()}
        if not capacities:
            return 0
        snapshot = await self._queue.preemption_snapshot(capacities)
        if not snapshot.waiting:
            return 0
        victims = plan_preemptions(snapshot.waiting, snapshot.loads, snapshot.running, self._preempting)
        asked = 0
        for victim in victims:
            if victim.job_id not in self._live:
                continue
            self._preempting[victim.job_id] = now
            if await self._hub.send(victim.worker_id, {"type": proto.PREEMPT, "job_id": victim.job_id}):
                asked += 1
            else:
                self._preempting.pop(victim.job_id, None)
        return asked

    async def run(self) -> None:
        """Dispatch until cancelled. A new job wakes the loop at once, otherwise it runs every interval."""
        while True:
            try:
                await self.dispatch_once()
                await self.preempt_once()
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
    "Unfinished",
    "active_broker",
    "job_timeout_seconds",
    "set_active_broker",
]
