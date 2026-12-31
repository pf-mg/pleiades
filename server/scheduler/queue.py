"""The job queue in PostgreSQL.

``pleiades.jobs`` is the queue. ``claim_next`` hands one ``queued`` job to a worker with
``SELECT ... FOR UPDATE SKIP LOCKED`` and gives it a lease (state ``leased``). Two claims can
never receive the same job: the row lock is taken inside the transaction that changes the state.

A worker only receives a job when all of these hold:

* the worker is ``online`` (not paused, offline or revoked) and has a free slot, where the number of
  slots is the ``ready`` capacity it announced (the ``capacity`` argument);
* the model is announced by the worker on a secure runtime, or the worker is in ``warn_only`` mode
  (the same rule as ``server.governance.model_catalog``);
* the model has ``worker_models.fit_status = 'fits'`` on that worker, and a ``pending_approval`` model is
  served only as ``minha-gpu/<model>`` to the worker's Owner (``claim_eligible``);
* the owner of a worker is the ``owner_user_id`` of its row, compared with the ``user_id`` column of
  the job. A worker without ``owner_user_id`` has no owner: it takes no ``minha-gpu/<model>`` job and, when
  it is ``private``, no job at all. There is no e-mail match;
* the worker has fewer active jobs (``leased`` or ``running``) of that model than the sum of the
  ``max_concurrency`` of its secure runtimes for the model;
* the job is ``queued`` and its ``not_before`` has passed.

Claims of one worker are serialized by a row lock on the worker, so the two limits cannot be
exceeded by concurrent claims. It also orders a claim against ``disconnect`` and ``expire_stale``
of the worker hub, which update the same row.

``requeue_expired`` and ``fail`` apply the retry rule of ``server.scheduler.retry``: each failure counts an
attempt, a retryable one waits 10, 30 and 90 s before the job can be claimed again (any worker may take it),
and the failure after the third retry ends the job as ``max_retries_exceeded``.

The module does not import the gateway, so it can be tested alone.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
import uuid
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from typing import Any, Callable, Collection, Mapping, Optional

from server.governance.model_catalog import serves_cluster
from server.scheduler import retry
from server.workers.pause import not_paused_sql

logger = logging.getLogger(__name__)

DEFAULT_LEASE_SECONDS = 60
DEFAULT_SWEEP_SECONDS = 5

ACTIVE_STATES = ("leased", "running")

NORMAL_PRIORITY = 0
LOW_PRIORITY = 10
ANY_MODEL = "auto"
OWN_GPU_PREFIX = "minha-gpu/"
# The owner of a shared worker goes before every other job on it.
OWNER_PRIORITY = -10


def real_model(model: str) -> str:
    """``minha-gpu/<model>`` is stored in the queue with its prefix; the worker runs ``<model>``."""
    return model[len(OWN_GPU_PREFIX) :] if model.startswith(OWN_GPU_PREFIX) else model


FITS = "fits"
PENDING_APPROVAL = "pending_approval"


def claim_eligible(
    *,
    job_model: str,
    job_user_id: str,
    owner_user_id: Optional[str],
    sharing: Optional[str],
    fit_status: Optional[str],
    catalog_state: Optional[str],
    worker_id: Optional[str] = None,
    excluded_workers: Collection[str] = (),
) -> bool:
    """Pure mirror of the ``claim_next`` model filter for one ``worker_models`` row.

    * the row must have Fit_Status ``fits``;
    * a worker in ``excluded_workers`` of the job (it reported ``model_offloaded`` for it) never takes it (7.5);
    * ``minha-gpu/<model>`` goes only to the worker of its requester (the Owner);
    * a private worker takes only the jobs of its Owner, so a private worker without ``owner_user_id`` takes none;
    * a ``pending_approval`` model is served only for ``minha-gpu/<model>`` requested by the Owner.

    Secure runtime, capacity and concurrency limits are not part of this function.
    """
    if fit_status != FITS:
        return False
    if worker_id is not None and worker_id in excluded_workers:
        return False
    owner = (owner_user_id or "").strip().lower()
    requester = (job_user_id or "").strip().lower()
    is_owner = bool(owner) and requester == owner
    if job_model.startswith(OWN_GPU_PREFIX):
        return is_owner
    # ``None`` means the caller has no sharing information (legacy rows); any known or unknown string is judged by the allow-list.
    if sharing is not None and not serves_cluster(sharing) and not is_owner:
        return False
    return catalog_state != PENDING_APPROVAL


def _count_by_real_model(rows: Any, key: str = "model") -> dict[str, int]:
    counts: dict[str, int] = {}
    for row in rows:
        name = real_model(getattr(row, key))
        counts[name] = counts.get(name, 0) + int(row.n)
    return counts


def lease_seconds(env: Optional[Mapping[str, str]] = None) -> int:
    env = os.environ if env is None else env
    try:
        return max(1, int(env.get("PLEIADES_LEASE_SECONDS") or DEFAULT_LEASE_SECONDS))
    except ValueError:
        return DEFAULT_LEASE_SECONDS


@dataclass(frozen=True)
class Job:
    id: str
    # The requester's User_Id, which the queue matches with ``owner_user_id``.
    user_id: str
    model: str
    priority: int
    attempt: int
    stream: bool
    payload: Optional[dict[str, Any]]
    worker_id: Optional[str] = None
    lease_expires_at: Optional[datetime] = None


@dataclass(frozen=True)
class JobStatus:
    state: str
    worker_id: Optional[str]
    error_code: Optional[str]


@dataclass(frozen=True)
class Checkpoint:
    """The output of a job generated so far: ``seq`` is the last chunk it holds."""

    seq: int
    text: str
    reasoning: str


@dataclass(frozen=True)
class PreemptionSnapshot:
    waiting: tuple[Any, ...]
    loads: tuple[Any, ...]
    running: tuple[Any, ...]


def _utcnow() -> datetime:
    return datetime.now(timezone.utc)


def _as_dict(value: Any) -> dict[str, Any]:
    if isinstance(value, Mapping):
        return dict(value)
    if isinstance(value, (str, bytes)) and value:
        loaded = json.loads(value)
        return loaded if isinstance(loaded, dict) else {}
    return {}


def _runtime_secure(security: Mapping[str, Any], runtime: str, warn_only: bool) -> bool:
    """Same rule as the model catalog: the check passed, or the worker is in warn-only mode."""
    if warn_only:
        return True
    report = (security.get("runtimes") or {}).get(runtime)
    return isinstance(report, Mapping) and report.get("ok") is True


class PostgresJobQueue:
    """The queue on PostgreSQL through SQLAlchemy, run in worker threads."""

    def __init__(
        self,
        database_url: str,
        *,
        lease_seconds: float = DEFAULT_LEASE_SECONDS,
        clock: Callable[[], datetime] = _utcnow,
    ) -> None:
        from sqlalchemy import create_engine  # noqa: PLC0415

        from server.database import sqlalchemy_url  # noqa: PLC0415

        self._engine = create_engine(sqlalchemy_url(database_url), pool_pre_ping=True, pool_size=5, max_overflow=5)
        self.lease_seconds = float(lease_seconds)
        self._clock = clock

    def dispose(self) -> None:
        self._engine.dispose()

    # -- enqueue --

    async def enqueue(
        self,
        job_id: str,
        user_id: str,
        model: str,
        payload: Optional[Mapping[str, Any]] = None,
        *,
        priority: int = 0,
        stream: bool = False,
        not_before: Optional[datetime] = None,
    ) -> None:
        await asyncio.to_thread(self._enqueue, job_id, user_id, model, payload, priority, stream, not_before)

    def _enqueue(
        self,
        job_id: str,
        user_id: str,
        model: str,
        payload: Optional[Mapping[str, Any]],
        priority: int,
        stream: bool,
        not_before: Optional[datetime],
    ) -> None:
        from sqlalchemy import text  # noqa: PLC0415

        with self._engine.begin() as conn:
            conn.execute(
                text(
                    'INSERT INTO "pleiades"."jobs" (id, user_id, model, priority, payload, stream, not_before) '
                    "VALUES (:id, CAST(:user_id AS uuid), :model, :priority, CAST(:payload AS jsonb), :stream, COALESCE(:nb, now()))"
                ),
                {
                    "id": job_id,
                    "user_id": user_id,
                    "model": model,
                    "priority": priority,
                    "payload": None if payload is None else json.dumps(payload),
                    "stream": stream,
                    "nb": not_before,
                },
            )

    # -- claim --

    async def claim_next(self, worker_id: str, capacity: int) -> Optional[Job]:
        """Lease the best queued job the worker may run, or ``None``.

        ``capacity`` is the number of jobs the worker accepts now (``WorkerHub.capacity``).
        """
        if capacity <= 0:
            return None
        return await asyncio.to_thread(self._claim_next, worker_id, capacity)

    def _claim_next(self, worker_id: str, capacity: int) -> Optional[Job]:
        from sqlalchemy import text  # noqa: PLC0415

        now = self._clock()
        with self._engine.begin() as conn:
            worker = conn.execute(
                text(
                    'SELECT state, security, mode, owner_user_id::text AS owner_user_id, sharing, '
                    "NOT " + not_paused_sql("w") + " AS paused "
                    'FROM "pleiades"."workers" w '
                    "WHERE id = :id FOR UPDATE"
                ),
                {"id": worker_id},
            ).first()
            if worker is None or worker.state != "online" or worker.paused:
                return None
            active = conn.execute(
                text(
                    'SELECT model, count(*) AS n FROM "pleiades"."jobs" '
                    "WHERE worker_id = :id AND state = ANY(:states) GROUP BY model"
                ),
                {"id": worker_id, "states": list(ACTIVE_STATES)},
            ).all()
            running = _count_by_real_model(active)
            if sum(running.values()) >= capacity:
                return None
            security = _as_dict(worker.security)
            warn_only = worker.mode == "warn_only"
            limits: dict[str, int] = {}
            pending: set[str] = set()
            for row in conn.execute(
                text(
                    "SELECT m.model, m.runtime, m.max_concurrency, c.state AS catalog_state "
                    'FROM "pleiades"."worker_models" m LEFT JOIN "pleiades"."models" c ON c.model = m.model '
                    "WHERE m.worker_id = :id AND m.fit_status = 'fits'"
                ),
                {"id": worker_id},
            ):
                if _runtime_secure(security, row.runtime, warn_only):
                    limits[row.model] = limits.get(row.model, 0) + max(1, int(row.max_concurrency or 1))
                    if row.catalog_state == PENDING_APPROVAL:
                        pending.add(row.model)
            own_models = sorted(m for m, limit in limits.items() if running.get(m, 0) < limit)
            # A pending_approval model is served only as ``minha-gpu/<model>`` to its Owner.
            models = [m for m in own_models if m not in pending]
            if not own_models:
                return None
            # An own-GPU job (``minha-gpu/<model>``) goes only to the worker of its
            # requester, a private worker takes only the jobs of its owner, and on the worker of a person the jobs
            # of that person go before all others.
            owner = (worker.owner_user_id or "").strip().lower()
            # Private without an owner serves nobody: ``(NOT :private OR :owner <> '' ...)`` below.
            private = not serves_cluster(worker.sharing)
            job = conn.execute(
                text(
                    'SELECT id FROM "pleiades"."jobs" '
                    "WHERE state = 'queued' AND not_before <= :now AND NOT (:wid = ANY(excluded_workers)) AND ("
                    "(model = ANY(CAST(:models AS text[])) AND (NOT :private OR (:owner <> '' AND user_id = CAST(NULLIF(:owner, '') AS uuid)))) "
                    "OR (:owner <> '' AND model = ANY(CAST(:own_models AS text[])) AND user_id = CAST(NULLIF(:owner, '') AS uuid))) "
                    "ORDER BY (:owner <> '' AND user_id = CAST(NULLIF(:owner, '') AS uuid)) DESC, priority, created_at "
                    "FOR UPDATE SKIP LOCKED LIMIT 1"
                ),
                {
                    "models": models,
                    "own_models": [OWN_GPU_PREFIX + m for m in own_models] if owner else [],
                    "owner": owner,
                    "private": private,
                    "now": now,
                    "wid": worker_id,
                },
            ).first()
            if job is None:
                return None
            row = conn.execute(
                text(
                    'UPDATE "pleiades"."jobs" SET state = \'leased\', worker_id = :w, lease_expires_at = :lease '
                    "WHERE id = :id "
                    "RETURNING id, user_id::text AS user_id, model, priority, attempt, stream, payload, worker_id, lease_expires_at"
                ),
                {"w": worker_id, "lease": now + timedelta(seconds=self.lease_seconds), "id": job.id},
            ).one()
        return Job(
            id=row.id,
            user_id=row.user_id,
            model=row.model,
            priority=row.priority,
            attempt=row.attempt,
            stream=row.stream,
            payload=None if row.payload is None else _as_dict(row.payload),
            worker_id=row.worker_id,
            lease_expires_at=row.lease_expires_at,
        )

    # -- idle hardware --

    async def idle_hardware(self, model: str, capacities: Mapping[str, int]) -> bool:
        """Idle hardware for ``model`` (any model for ``auto``).

        True when no job of an inside-quota user waits for the model and a connected worker is online, has a free
        slot (``capacities`` is the ``ready`` capacity of each connected worker) and a free secure runtime slot
        for the model.
        """
        return await asyncio.to_thread(self._idle_hardware, model, dict(capacities))

    def _idle_hardware(self, model: str, capacities: dict[str, int]) -> bool:
        from sqlalchemy import text  # noqa: PLC0415

        any_model = model == ANY_MODEL
        ids = [worker_id for worker_id, capacity in capacities.items() if capacity > 0]
        if not ids:
            return False
        params = {"model": model, "any": any_model, "ids": ids, "low": LOW_PRIORITY, "states": list(ACTIVE_STATES)}
        with self._engine.connect() as conn:
            waiting = conn.execute(
                text(
                    'SELECT count(*) FROM "pleiades"."jobs" WHERE state = \'queued\' AND priority < :low '
                    "AND model NOT LIKE 'minha-gpu/%' AND (:any OR model = :model)"
                ),
                params,
            ).scalar_one()
            if waiting:
                return False
            workers = {
                row.id: row
                for row in conn.execute(
                    text(
                        'SELECT id, security, mode FROM "pleiades"."workers" '
                        "WHERE id = ANY(:ids) AND state = 'online' AND " + not_paused_sql("workers") + " "
                        "AND sharing = 'shared'"
                    ),
                    params,
                )
            }
            active: dict[str, dict[str, int]] = {}
            for row in conn.execute(
                text(
                    'SELECT worker_id, model, count(*) AS n FROM "pleiades"."jobs" '
                    "WHERE worker_id = ANY(:ids) AND state = ANY(:states) GROUP BY worker_id, model"
                ),
                params,
            ):
                per_worker = active.setdefault(row.worker_id, {})
                per_worker[real_model(row.model)] = per_worker.get(real_model(row.model), 0) + int(row.n)
            limits: dict[str, dict[str, int]] = {}
            for row in conn.execute(
                text(
                    'SELECT worker_id, model, runtime, max_concurrency FROM "pleiades"."worker_models" '
                    "WHERE worker_id = ANY(:ids) AND (:any OR model = :model)"
                ),
                params,
            ):
                worker = workers.get(row.worker_id)
                if worker is None:
                    continue
                if _runtime_secure(_as_dict(worker.security), row.runtime, worker.mode == "warn_only"):
                    per_model = limits.setdefault(row.worker_id, {})
                    per_model[row.model] = per_model.get(row.model, 0) + max(1, int(row.max_concurrency or 1))
        for worker_id, per_model in limits.items():
            running = active.get(worker_id, {})
            if sum(running.values()) >= capacities[worker_id]:
                continue
            if any(running.get(name, 0) < limit for name, limit in per_model.items()):
                return True
        return False

    # -- own GPU --

    async def own_worker_available(self, user_id: str, model: str) -> bool:
        """The ``minha-gpu/<model>`` request of ``user_id`` has an online worker of that account that serves the model."""
        return await asyncio.to_thread(self._own_worker_available, user_id, real_model(model))

    def _own_worker_available(self, user_id: str, model: str) -> bool:
        return self._own_worker_rows(user_id, model, False)

    async def own_worker_paused(self, user_id: str, model: str) -> bool:
        """The ``minha-gpu/<model>`` request of ``user_id`` has an online worker that serves the model but is under a Timed_Pause."""
        return await asyncio.to_thread(self._own_worker_rows, user_id, real_model(model), True)

    def _own_worker_rows(self, user_id: str, model: str, paused: bool) -> bool:
        from sqlalchemy import text  # noqa: PLC0415

        try:
            who = str(uuid.UUID(str(user_id)))
        except ValueError:
            return False
        pause_test = ("NOT " if paused else "") + not_paused_sql("w")
        with self._engine.connect() as conn:
            rows = conn.execute(
                text(
                    'SELECT w.security, w.mode, m.runtime FROM "pleiades"."workers" w '
                    'JOIN "pleiades"."worker_models" m ON m.worker_id = w.id::text '
                    f"WHERE w.state = 'online' AND {pause_test} AND w.owner_user_id = CAST(:owner AS uuid) AND m.model = :model"
                ),
                {"owner": who, "model": model},
            ).all()
        return any(_runtime_secure(_as_dict(r.security), r.runtime, r.mode == "warn_only") for r in rows)

    # -- preemption --

    async def preemption_snapshot(self, capacities: Mapping[str, int]) -> "PreemptionSnapshot":
        """Waiting inside-quota jobs, the load of the workers and their running jobs.

        Empty when no inside-quota job waits, which is the usual case and costs one query.
        """
        return await asyncio.to_thread(self._preemption_snapshot, dict(capacities))

    def _preemption_snapshot(self, capacities: dict[str, int]) -> "PreemptionSnapshot":
        from sqlalchemy import text  # noqa: PLC0415

        from server.scheduler.preemption import RunningJob, WaitingJob, WorkerLoad  # noqa: PLC0415

        ids = list(capacities)
        params = {"low": LOW_PRIORITY, "now": self._clock(), "ids": ids, "states": list(ACTIVE_STATES)}
        with self._engine.connect() as conn:
            waiting = [
                WaitingJob(r.id, real_model(r.model), r.user_id, r.model.startswith(OWN_GPU_PREFIX))
                for r in conn.execute(
                    text(
                        'SELECT id, model, user_id::text AS user_id FROM "pleiades"."jobs" WHERE state = \'queued\' AND priority < :low '
                        "AND not_before <= :now ORDER BY priority, created_at"
                    ),
                    params,
                )
            ]
            if not waiting or not ids:
                return PreemptionSnapshot((), (), ())
            workers = {
                r.id: r
                for r in conn.execute(
                    text(
                        'SELECT id, state, security, mode, owner_user_id::text AS owner_user_id, sharing '
                        'FROM "pleiades"."workers" '
                        "WHERE id = ANY(:ids) AND state IN ('online', 'paused')"
                    ),
                    params,
                )
            }
            running: dict[str, dict[str, int]] = {}
            for r in conn.execute(
                text(
                    'SELECT worker_id, model, count(*) AS n FROM "pleiades"."jobs" '
                    "WHERE worker_id = ANY(:ids) AND state = ANY(:states) GROUP BY worker_id, model"
                ),
                params,
            ):
                per_worker = running.setdefault(r.worker_id, {})
                per_worker[real_model(r.model)] = per_worker.get(real_model(r.model), 0) + int(r.n)
            limits: dict[str, dict[str, int]] = {}
            for r in conn.execute(
                text(
                    'SELECT worker_id, model, runtime, max_concurrency FROM "pleiades"."worker_models" '
                    "WHERE worker_id = ANY(:ids)"
                ),
                params,
            ):
                worker = workers.get(r.worker_id)
                if worker is not None and _runtime_secure(_as_dict(worker.security), r.runtime, worker.mode == "warn_only"):
                    per_model = limits.setdefault(r.worker_id, {})
                    per_model[r.model] = per_model.get(r.model, 0) + max(1, int(r.max_concurrency or 1))
            victims = [
                RunningJob(r.id, r.worker_id, real_model(r.model), r.priority, r.started_at, r.user_id)
                for r in conn.execute(
                    text(
                        'SELECT id, worker_id, model, priority, started_at, user_id::text AS user_id FROM "pleiades"."jobs" '
                        "WHERE worker_id = ANY(:ids) AND state = 'running' AND priority >= :low"
                    ),
                    params,
                )
            ]
        loads = tuple(
            WorkerLoad(
                worker_id,
                capacities[worker_id] if row.state == "online" else sum(running.get(worker_id, {}).values()),
                limits.get(worker_id, {}),
                running.get(worker_id, {}),
                row.owner_user_id or None,
                not serves_cluster(row.sharing),
            )
            for worker_id, row in workers.items()
        )
        return PreemptionSnapshot(tuple(waiting), loads, tuple(victims))

    async def preempt(self, job_id: str, worker_id: str) -> bool:
        """The worker stopped the job on request. It goes back to the queue at once, without counting a failure."""
        return await asyncio.to_thread(self._preempt, job_id, worker_id)

    def _preempt(self, job_id: str, worker_id: str) -> bool:
        from sqlalchemy import text  # noqa: PLC0415

        with self._engine.begin() as conn:
            row = conn.execute(
                text(
                    'UPDATE "pleiades"."jobs" SET state = \'queued\', worker_id = NULL, lease_expires_at = NULL, '
                    "not_before = :now, error_code = 'preempted' "
                    "WHERE id = :id AND worker_id = :w AND state = ANY(:states) RETURNING id"
                ),
                {"now": self._clock(), "id": job_id, "w": worker_id, "states": list(ACTIVE_STATES)},
            ).first()
        return row is not None

    # -- checkpoints --

    async def save_checkpoint(self, job_id: str, seq: int, text_: str, reasoning: str) -> None:
        """Store the output generated up to chunk ``seq`` that no earlier checkpoint holds."""
        await asyncio.to_thread(self._save_checkpoint, job_id, seq, text_, reasoning)

    def _save_checkpoint(self, job_id: str, seq: int, text_: str, reasoning: str) -> None:
        from sqlalchemy import text  # noqa: PLC0415

        with self._engine.begin() as conn:
            conn.execute(
                text(
                    'INSERT INTO "pleiades"."job_checkpoints" (job_id, seq, text, reasoning) '
                    "VALUES (:id, :seq, :text, :reasoning) ON CONFLICT DO NOTHING"
                ),
                {"id": job_id, "seq": seq, "text": text_, "reasoning": reasoning},
            )

    async def load_checkpoint(self, job_id: str) -> Optional["Checkpoint"]:
        """All the output stored for the job, joined in order, or ``None`` when nothing was stored."""
        return await asyncio.to_thread(self._load_checkpoint, job_id)

    def _load_checkpoint(self, job_id: str) -> Optional["Checkpoint"]:
        from sqlalchemy import text  # noqa: PLC0415

        with self._engine.connect() as conn:
            rows = conn.execute(
                text('SELECT seq, text, reasoning FROM "pleiades"."job_checkpoints" WHERE job_id = :id ORDER BY seq'),
                {"id": job_id},
            ).all()
        if not rows:
            return None
        return Checkpoint(rows[-1].seq, "".join(r.text for r in rows), "".join(r.reasoning for r in rows))

    async def purge_checkpoints(self, job_id: str) -> None:
        """The answer is not kept after the job ended."""
        await asyncio.to_thread(self._purge_checkpoints, job_id)

    def _purge_checkpoints(self, job_id: str) -> None:
        from sqlalchemy import text  # noqa: PLC0415

        with self._engine.begin() as conn:
            conn.execute(text('DELETE FROM "pleiades"."job_checkpoints" WHERE job_id = :id'), {"id": job_id})

    # -- lease --

    async def mark_running(self, job_id: str, worker_id: str) -> bool:
        """``leased`` to ``running`` when the worker starts the job. ``False`` when the job is not its leased job."""
        return await asyncio.to_thread(self._mark_running, job_id, worker_id)

    def _mark_running(self, job_id: str, worker_id: str) -> bool:
        from sqlalchemy import text  # noqa: PLC0415

        with self._engine.begin() as conn:
            row = conn.execute(
                text(
                    'UPDATE "pleiades"."jobs" SET state = \'running\', started_at = COALESCE(started_at, :now), '
                    "lease_expires_at = :lease WHERE id = :id AND worker_id = :w AND state = 'leased' RETURNING id"
                ),
                {
                    "now": self._clock(),
                    "lease": self._clock() + timedelta(seconds=self.lease_seconds),
                    "id": job_id,
                    "w": worker_id,
                },
            ).first()
        return row is not None

    async def renew_lease(self, job_id: str, worker_id: str) -> bool:
        """Extend the lease of an active job of this worker. ``False`` when the worker no longer holds it."""
        return await asyncio.to_thread(self._renew_lease, job_id, worker_id)

    def _renew_lease(self, job_id: str, worker_id: str) -> bool:
        from sqlalchemy import text  # noqa: PLC0415

        with self._engine.begin() as conn:
            row = conn.execute(
                text(
                    'UPDATE "pleiades"."jobs" SET lease_expires_at = :lease '
                    "WHERE id = :id AND worker_id = :w AND state = ANY(:states) RETURNING id"
                ),
                {
                    "lease": self._clock() + timedelta(seconds=self.lease_seconds),
                    "id": job_id,
                    "w": worker_id,
                    "states": list(ACTIVE_STATES),
                },
            ).first()
        return row is not None

    async def requeue_expired(self) -> list[str]:
        """Apply the retry rule to the jobs whose lease ended. Returns their ids."""
        return await asyncio.to_thread(self._requeue_expired)

    def _requeue_expired(self) -> list[str]:
        from sqlalchemy import text  # noqa: PLC0415

        where = (
            "id IN (SELECT id FROM \"pleiades\".\"jobs\" "
            "WHERE state = ANY(:states) AND lease_expires_at < :now FOR UPDATE SKIP LOCKED)"
        )
        with self._engine.begin() as conn:
            rows = conn.execute(
                text(retry.requeue_sql(where)),
                {"states": list(ACTIVE_STATES), "now": self._clock(), "code": retry.LEASE_EXPIRED},
            ).all()
        return [r.id for r in rows]

    async def fail(
        self, job_id: str, worker_id: str, error_code: str, retryable: bool = False
    ) -> Optional[str]:
        """A worker reported an error for its job. Returns the new state, or ``None`` when it is not its active job.

        The server lists in ``server.scheduler.retry`` decide; ``retryable`` only matters for a code in neither list.
        """
        return await asyncio.to_thread(self._fail, job_id, worker_id, error_code, retryable)

    def _fail(self, job_id: str, worker_id: str, error_code: str, retryable: bool) -> Optional[str]:
        from sqlalchemy import text  # noqa: PLC0415

        now = self._clock()
        with self._engine.begin() as conn:
            if retry.is_retryable(error_code, retryable):
                row = conn.execute(
                    text(retry.requeue_sql("id = :id AND worker_id = :w AND state = ANY(:states)")),
                    {"id": job_id, "w": worker_id, "states": list(ACTIVE_STATES), "now": now, "code": error_code},
                ).first()
            else:
                row = conn.execute(
                    text(
                        'UPDATE "pleiades"."jobs" SET state = \'failed\', finished_at = :now, error_code = :code, '
                        "lease_expires_at = NULL "
                        "WHERE id = :id AND worker_id = :w AND state = ANY(:states) RETURNING id, state"
                    ),
                    {"id": job_id, "w": worker_id, "states": list(ACTIVE_STATES), "now": now, "code": error_code},
                ).first()
        return None if row is None else row.state

    async def complete(self, job_id: str, worker_id: str, finish_reason: str, usage: Mapping[str, int]) -> bool:
        """The worker finished its job. ``False`` when the job is no longer an active job of this worker."""
        return await asyncio.to_thread(self._complete, job_id, worker_id, finish_reason, usage)

    def _complete(self, job_id: str, worker_id: str, finish_reason: str, usage: Mapping[str, int]) -> bool:
        from sqlalchemy import text  # noqa: PLC0415

        with self._engine.begin() as conn:
            row = conn.execute(
                text(
                    'UPDATE "pleiades"."jobs" SET state = \'done\', finished_at = :now, lease_expires_at = NULL, '
                    "usage = CAST(:usage AS jsonb) "
                    "WHERE id = :id AND worker_id = :w AND state = ANY(:states) RETURNING id"
                ),
                {
                    "now": self._clock(),
                    "usage": json.dumps({**usage, "finish_reason": finish_reason}),
                    "id": job_id,
                    "w": worker_id,
                    "states": list(ACTIVE_STATES),
                },
            ).first()
        return row is not None

    async def cancel(self, job_id: str) -> Optional[str]:
        """End a job that has not finished (the client went away). Returns the worker that held it, if any."""
        return await asyncio.to_thread(self._cancel, job_id)

    def _cancel(self, job_id: str) -> Optional[str]:
        from sqlalchemy import text  # noqa: PLC0415

        with self._engine.begin() as conn:
            row = conn.execute(
                text(
                    'UPDATE "pleiades"."jobs" SET state = \'cancelled\', finished_at = :now, lease_expires_at = NULL '
                    "WHERE id = :id AND state IN ('queued', 'leased', 'running', 'preempted') RETURNING worker_id"
                ),
                {"now": self._clock(), "id": job_id},
            ).first()
        return None if row is None else row.worker_id

    async def status(self, job_id: str) -> Optional[JobStatus]:
        return await asyncio.to_thread(self._status, job_id)

    def _status(self, job_id: str) -> Optional[JobStatus]:
        from sqlalchemy import text  # noqa: PLC0415

        with self._engine.connect() as conn:
            row = conn.execute(
                text('SELECT state, worker_id, error_code FROM "pleiades"."jobs" WHERE id = :id'), {"id": job_id}
            ).first()
        return None if row is None else JobStatus(row.state, row.worker_id, row.error_code)

    async def run(self, interval: float = DEFAULT_SWEEP_SECONDS) -> None:
        """Requeue expired leases every ``interval`` seconds until cancelled."""
        while True:
            try:
                expired = await self.requeue_expired()
                if expired:
                    logger.warning("%d jobs lost their lease and went back to the queue", len(expired))
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001
                logger.exception("lease sweep failed")
            await asyncio.sleep(interval)


__all__ = ["Checkpoint", "Job", "claim_eligible", "JobStatus", "PreemptionSnapshot", "PostgresJobQueue", "lease_seconds"]
