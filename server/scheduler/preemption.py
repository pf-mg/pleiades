"""Choosing which running job to interrupt (Requirements 14.1, 28.5 and 28.6).

A job of a person inside the quota (priority below ``LOW_PRIORITY``) that waits while no worker has a free slot for its
model may take the slot of a running job of a person over the quota (priority ``LOW_PRIORITY`` or higher). The functions
here are pure: they receive the state read from the database and return the victims. ``JobBroker`` sends ``preempt`` to the
workers that hold them.

``select_victim`` picks, among the interruptible jobs whose slot would let the waiting job run, the one that started last,
because it has the least output to resume from. ``plan_preemptions`` serves the waiting jobs in order, counts the slots
that are already being freed and never takes two victims for one waiting job.

Personal workers (Requirements 28.5 and 28.6): a ``minha-gpu/<model>`` job (``own``) runs only on a worker owned by
its requester, and a private worker serves only its owner. The owner of a worker is never chosen as the victim on it,
whatever the priority of the owner's job.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import Collection, Mapping, Optional, Sequence

from server.scheduler.queue import LOW_PRIORITY


def _same(left: Optional[str], right: Optional[str]) -> bool:
    if not left or not right:
        return False
    return left.strip().lower() == right.strip().lower()


@dataclass(frozen=True)
class WorkerLoad:
    """Slots of one worker. ``limits`` is the concurrency of each model it may run, ``running`` the active jobs by model."""

    worker_id: str
    capacity: int
    limits: Mapping[str, int]
    running: Mapping[str, int]
    owner: Optional[str] = None
    private: bool = False

    def accepts(self, requester: Optional[str], own: bool) -> bool:
        """May a waiting job of ``requester`` run here? Own-GPU jobs and private workers belong to the owner."""
        if own or self.private:
            return _same(self.owner, requester)
        return True

    def can_run(self, model: str) -> bool:
        return sum(self.running.values()) < self.capacity and self.running.get(model, 0) < self.limits.get(model, 0)

    def serves(self, model: str) -> bool:
        return self.limits.get(model, 0) > 0

    def release(self, model: str) -> "WorkerLoad":
        running = {name: n for name, n in self.running.items() if name != model}
        left = self.running.get(model, 0) - 1
        if left > 0:
            running[model] = left
        return WorkerLoad(self.worker_id, self.capacity, self.limits, running, self.owner, self.private)

    def occupy(self, model: str) -> "WorkerLoad":
        running = {**self.running, model: self.running.get(model, 0) + 1}
        return WorkerLoad(self.worker_id, self.capacity, self.limits, running, self.owner, self.private)


@dataclass(frozen=True)
class RunningJob:
    job_id: str
    worker_id: str
    model: str
    priority: int
    started_at: Optional[datetime] = None
    email: Optional[str] = None

    @property
    def interruptible(self) -> bool:
        return self.priority >= LOW_PRIORITY


@dataclass(frozen=True)
class WaitingJob:
    """``own`` marks a ``minha-gpu/<model>`` job: ``model`` is the real model name and only the worker of ``email`` runs it."""

    job_id: str
    model: str
    email: Optional[str] = None
    own: bool = False


def select_victim(
    model: str,
    loads: Sequence[WorkerLoad],
    running: Sequence[RunningJob],
    requester: Optional[str] = None,
    own: bool = False,
) -> Optional[RunningJob]:
    """The job to interrupt for a waiting job of ``model``, or ``None`` when a slot is free or nothing helps.

    The owner of a worker is never the victim on it (Requirement 28.5).
    """
    by_worker = {load.worker_id: load for load in loads if load.serves(model) and load.accepts(requester, own)}
    if not by_worker or any(load.can_run(model) for load in by_worker.values()):
        return None
    candidates = [
        job
        for job in running
        if job.interruptible
        and job.worker_id in by_worker
        and not _same(by_worker[job.worker_id].owner, job.email)
        and by_worker[job.worker_id].release(job.model).can_run(model)
    ]
    if not candidates:
        return None
    return max(candidates, key=lambda job: (job.started_at is not None, job.started_at or datetime.min, job.job_id))


def plan_preemptions(
    waiting: Sequence[WaitingJob],
    loads: Sequence[WorkerLoad],
    running: Sequence[RunningJob],
    preempting: Collection[str] = (),
) -> list[RunningJob]:
    """Victims for the waiting jobs, in order. ``preempting`` holds jobs that were asked to stop and still run."""
    state = {load.worker_id: load for load in loads}
    for job in running:
        if job.job_id in preempting and job.worker_id in state:
            state[job.worker_id] = state[job.worker_id].release(job.model)
    candidates = [job for job in running if job.job_id not in preempting]
    victims: list[RunningJob] = []
    for job in waiting:
        free = next(
            (w for w, load in state.items() if load.accepts(job.email, job.own) and load.can_run(job.model)), None
        )
        if free is not None:
            state[free] = state[free].occupy(job.model)
            continue
        victim = select_victim(job.model, list(state.values()), candidates, job.email, job.own)
        if victim is None:
            continue
        candidates.remove(victim)
        victims.append(victim)
        state[victim.worker_id] = state[victim.worker_id].release(victim.model).occupy(job.model)
    return victims


__all__ = ["RunningJob", "WaitingJob", "WorkerLoad", "plan_preemptions", "select_victim"]
