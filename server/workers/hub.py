"""The worker WebSocket: ``/pleiades/worker/ws`` on the worker port.

The worker opens the connection (outbound only) with ``Authorization: Bearer <Worker_Token>``.
The first message must be ``hello``. After it the server marks the worker online, stores its
hardware, security report and models, and sends ``policy``. The worker then sends ``heartbeat``
every ``PLEIADES_HEARTBEAT_SECONDS`` and ``ready`` with the number of jobs it accepts (``0``
pauses it).

A worker is unavailable after three heartbeat intervals without a heartbeat, or when its
connection ends. At that moment its jobs with a lease (``leased`` or ``running``) go back to
``queued``. A reconnecting worker starts with no jobs, so keeping the leases would only delay
the retry. Each of those jobs counts a failure (``worker_lost``) and follows the retry schedule of
``server.scheduler.retry`` (10, 30 and 90 s, then ``max_retries_exceeded``).

This module only receives and sends messages. ``chunk``, ``done``, ``error`` and ``preempted``
are handed to the listeners registered with ``add_job_listener`` (the provider and the queue).
Listeners must check that the job belongs to ``event.worker_id``. Jobs are assigned with
``send`` (``assign``, ``cancel``, ``preempt``).

The module does not import the gateway, so it can be tested alone.
"""

from __future__ import annotations

import asyncio
import json
import logging
import os
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta, timezone
from typing import Any, Awaitable, Callable, Mapping, Optional, Protocol

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from server.audit import AuditEvent, AuditSink, log_sink
from server.scheduler import retry
from server.workers import pause as pausing
from server.workers import protocol as proto
from server.workers.cloud import drop_cloud_models
from server.workers.model_push import WorkerSnapshot, is_cloud_reference
from server.workers.protocol import BenchmarkResult, Heartbeat, Hello, JobEvent, ProtocolError
from server.workers.registry import (
    ENROLL_AGAIN,
    TOKEN_PREFIX,
    WORKER_ROUTE_PREFIX,
    Rotation,
    WorkerIdentity,
    WorkerRegistry,
    bearer_token,
)

logger = logging.getLogger(__name__)

WS_PATH = f"{WORKER_ROUTE_PREFIX}/ws"
DEFAULT_HEARTBEAT_SECONDS = 15
MISSED_INTERVALS = 3
HELLO_TIMEOUT_SECONDS = 10.0
PAUSE_SWEEP_SECONDS = 5.0

CLOSE_POLICY = 1008
CLOSE_REPLACED = 4000
CLOSE_STALE = 4001
CLOSE_ENROLL_AGAIN = 4003  # the Worker_Token expired, was revoked or rotated away: the worker must enroll again

ONLINE = "online"
PAUSED = "paused"
OFFLINE = "offline"

MODEL_INSERT = (
    'INSERT INTO "pleiades"."worker_models" '
    "(worker_id, model, runtime, loaded, max_concurrency, format, quantization, context_loaded, fit_basis, state) "
    "VALUES (:id, :model, :runtime, :loaded, :mc, :format, :quant, :ctx, :fit, :state)"
)


def derive_model_state(*, loaded: bool, authorized: bool, fits: bool) -> str:
    """Model_State of an installed model on one Worker (Requirement 6.2).

    ``unavailable`` when it does not fit; ``serving`` only when loaded, authorized and fitting; otherwise
    ``loaded``, ``authorized`` or ``installed`` in that order of precedence.
    """
    if not fits:
        return "unavailable"
    if loaded and authorized:
        return "serving"
    if loaded:
        return "loaded"
    if authorized:
        return "authorized"
    return "installed"


def _model_state(m: proto.AnnouncedModel, authorized: bool) -> str:
    return derive_model_state(loaded=m.loaded, authorized=authorized, fits=m.state != "unavailable")


def _runtime_documents(hello: Hello) -> list[dict[str, Any]]:
    """``hello.runtimes`` as stored: details when the worker sent objects, bare names otherwise. No endpoint address."""
    by_name = {r.name: r for r in hello.runtime_info}
    documents: list[dict[str, Any]] = []
    for name in hello.runtimes:
        doc: dict[str, Any] = {"name": name}
        info = by_name.get(name)
        if info is not None:
            for key in ("version", "managed", "backend", "status"):
                value = getattr(info, key)
                if value is not None:
                    doc[key] = value
            if info.builds:
                doc["builds"] = [dict(b) for b in info.builds]
        documents.append(doc)
    return documents


def _model_rows(
    worker_id: str, models: tuple[proto.AnnouncedModel, ...], authorized: frozenset[str]
) -> list[dict[str, Any]]:
    return [
        {
            "id": worker_id, "model": m.name, "runtime": m.runtime, "loaded": m.loaded, "mc": m.max_concurrency,
            "format": m.format, "quant": m.quantization, "ctx": m.context_loaded, "fit": m.fit_basis or "gpu",
            "state": _model_state(m, m.name in authorized),
        }
        for m in models
    ]  # fmt: skip


JobListener = Callable[[JobEvent], Awaitable[None]]
PolicyProvider = Callable[[WorkerIdentity], Awaitable[dict[str, Any]]]
ChangeCallback = Callable[[], Awaitable[Any]]


def heartbeat_seconds(env: Optional[Mapping[str, str]] = None) -> int:
    env = os.environ if env is None else env
    try:
        return max(1, int(env.get("PLEIADES_HEARTBEAT_SECONDS") or DEFAULT_HEARTBEAT_SECONDS))
    except ValueError:
        return DEFAULT_HEARTBEAT_SECONDS


# --- storage -----------------------------------------------------------------------------


class WorkerStateStore(Protocol):
    """Worker liveness, hardware and models in ``pleiades.workers`` and ``pleiades.worker_models``."""

    async def connect(self, worker_id: str, hello: Hello, now: datetime) -> bool:
        """Mark the worker online and store what ``hello`` announced. ``False`` for a revoked or unknown worker."""
        ...

    async def heartbeat(self, worker_id: str, beat: Heartbeat, now: datetime) -> bool:
        """Store a heartbeat. ``False`` when the worker is not online or paused."""
        ...

    async def set_paused(self, worker_id: str, paused: bool) -> None: ...

    async def snapshot(self, worker_id: str) -> Optional[WorkerSnapshot]:
        """What the store knows about one worker (state, Agent_Version, capabilities, hardware, security)."""
        ...

    async def set_models(self, worker_id: str, models: tuple[proto.AnnouncedModel, ...]) -> None:
        """Replace the models of an online worker (it applied a new allocation)."""
        ...

    async def disconnect(self, worker_id: str) -> int:
        """Mark the worker offline and requeue its jobs. Returns how many jobs went back to the queue."""
        ...

    async def expire_stale(self, now: datetime, older_than_seconds: float) -> list[str]:
        """Mark offline the online or paused workers whose last heartbeat is older, and requeue their jobs."""
        ...

    async def start_pause(
        self, worker_id: str, duration_seconds: int, paused_by: str
    ) -> pausing.PauseApplied | pausing.PauseRefusal:
        """Set the Pause_State on the store clock. Refuses an unknown or revoked worker and a worker already paused."""
        ...

    async def end_pause(
        self, worker_id: str, *, only_by: Optional[str] = None
    ) -> pausing.PauseApplied | pausing.PauseRefusal:
        """Clear the Pause_State (idempotent: ``state`` is ``None`` when none was active).

        With ``only_by`` set, a Pause_State of another origin is refused with ``pause_set_by_admin``.
        """
        ...

    async def current_pause(self, worker_id: str) -> pausing.PauseApplied:
        """The active Pause_State of a worker, or ``None``, with the store time."""
        ...

    async def expire_pauses(self) -> list[pausing.ExpiredPause]:
        """Clear every Pause_State whose deadline has passed, whatever the state of the worker."""
        ...


@dataclass
class _Row:
    state: str = OFFLINE
    last_heartbeat_at: Optional[datetime] = None
    hardware: dict[str, Any] = field(default_factory=dict)
    security: dict[str, Any] = field(default_factory=dict)
    mode: str = "strict"
    models: dict[tuple[str, str], dict[str, Any]] = field(default_factory=dict)
    agent_version: Optional[str] = None
    capabilities: frozenset[str] = frozenset()
    runtimes: list[dict[str, Any]] = field(default_factory=list)
    inventory: dict[tuple[str, str], Optional[int]] = field(default_factory=dict)  # (model, runtime) -> size
    safety_state: str = "ok"
    safety: dict[str, Any] = field(default_factory=dict)  # the last ``safety`` object of a heartbeat


class MemoryWorkerStateStore:
    """In-process store, for tests. ``jobs`` maps a job id to ``{"worker_id", "state"}``."""

    def __init__(
        self, worker_ids: Optional[list[str]] = None, *, clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc)
    ) -> None:
        self.rows: dict[str, _Row] = {w: _Row() for w in worker_ids or []}
        self.pauses: dict[str, pausing.PauseState] = {}
        self._clock = clock
        self.jobs: dict[str, dict[str, Any]] = {}
        self.revoked: set[str] = set()
        self.owners: dict[str, str] = {}  # worker id -> owner_user_id, for ``snapshot``
        self.scope: dict[str, set[str]] = {}  # worker id -> authorized models; read only, like worker_model_scope

    def _requeue(self, worker_id: str) -> int:
        now = datetime.now(timezone.utc)
        count = 0
        for job in self.jobs.values():
            if job["worker_id"] == worker_id and job["state"] in ("leased", "running"):
                decision = retry.decide(job.get("attempt", 0), retry.WORKER_LOST, now)
                job["state"], job["attempt"] = decision.state, decision.attempt
                job["error_code"] = retry.WORKER_LOST
                if decision.state == retry.STATE_QUEUED:
                    job["worker_id"], job["not_before"] = None, decision.not_before
                count += 1
        return count

    async def connect(self, worker_id: str, hello: Hello, now: datetime) -> bool:
        if worker_id in self.revoked:
            return False
        row = self.rows.setdefault(worker_id, _Row())
        row.state, row.last_heartbeat_at = ONLINE, now
        row.hardware, row.security, row.mode = hello.hardware, hello.security, hello.mode
        # What ``hello`` says replaces what was stored. ``disconnect`` leaves both alone (Requirement 1.2).
        row.agent_version, row.capabilities = hello.version or None, hello.capabilities
        row.runtimes = _runtime_documents(hello)
        row.models = self._model_info(worker_id, hello.models)
        if hello.installed is not None:  # a hello without an inventory leaves the stored one alone
            row.inventory = {(m.name, "ollama"): m.size_bytes for m in hello.installed if not is_cloud_reference(m.name)}
        return True

    def _model_info(
        self, worker_id: str, models: tuple[proto.AnnouncedModel, ...]
    ) -> dict[tuple[str, str], dict[str, Any]]:
        authorized = self.scope.get(worker_id, set())
        return {
            (m.name, m.runtime): {
                "loaded": m.loaded, "max_concurrency": m.max_concurrency, "format": m.format,
                "quantization": m.quantization, "context_loaded": m.context_loaded,
                "fit_basis": m.fit_basis or "gpu", "state": _model_state(m, m.name in authorized),
            }
            for m in models
        }  # fmt: skip

    async def heartbeat(self, worker_id: str, beat: Heartbeat, now: datetime) -> bool:
        row = self.rows.get(worker_id)
        if row is None or row.state not in (ONLINE, PAUSED):
            return False
        row.last_heartbeat_at = now
        if beat.hardware is not None:
            row.hardware = beat.hardware
        if beat.security is not None:
            row.security = beat.security
        if beat.safety is not None and "state" in beat.safety:
            row.safety_state, row.safety = beat.safety["state"], dict(beat.safety)
        if beat.loaded_models is not None:
            for (name, _), info in row.models.items():
                info["loaded"] = name in beat.loaded_models
        return True

    async def snapshot(self, worker_id: str) -> Optional[WorkerSnapshot]:
        row = self.rows.get(worker_id)
        if row is None:
            return None
        state = "revoked" if worker_id in self.revoked else row.state
        return WorkerSnapshot(
            id=worker_id, name=worker_id, state=state, owner_user_id=self.owners.get(worker_id),
            agent_version=row.agent_version, capabilities=row.capabilities, hardware=dict(row.hardware),
            security=dict(row.security),
        )  # fmt: skip

    async def set_paused(self, worker_id: str, paused: bool) -> None:
        row = self.rows.get(worker_id)
        if row is not None and row.state in (ONLINE, PAUSED):
            row.state = PAUSED if paused else ONLINE

    async def set_models(self, worker_id: str, models: tuple[proto.AnnouncedModel, ...]) -> None:
        row = self.rows.get(worker_id)
        if row is not None and row.state in (ONLINE, PAUSED):
            row.models = self._model_info(worker_id, models)

    async def disconnect(self, worker_id: str) -> int:
        row = self.rows.get(worker_id)
        if row is not None and row.state != "revoked":
            row.state = OFFLINE
        return self._requeue(worker_id)

    def _pause_refusal(self, worker_id: str, now: datetime) -> Optional[pausing.PauseRefusal]:
        if worker_id in self.revoked:
            return pausing.PauseRefusal(pausing.WORKER_REVOKED, now)
        if worker_id not in self.rows:
            return pausing.PauseRefusal(pausing.WORKER_NOT_FOUND, now)
        return None

    async def start_pause(
        self, worker_id: str, duration_seconds: int, paused_by: str
    ) -> pausing.PauseApplied | pausing.PauseRefusal:
        now = self._clock()
        refusal = self._pause_refusal(worker_id, now)
        if refusal is not None:
            return refusal
        current = self.pauses.get(worker_id)
        if current is not None and current.active(now):
            return pausing.PauseRefusal(pausing.ALREADY_PAUSED, now, current)
        state = pausing.PauseState(paused_by, now, duration_seconds, pausing.pause_deadline(now, duration_seconds))
        self.pauses[worker_id] = state
        return pausing.PauseApplied(state, now)

    async def end_pause(
        self, worker_id: str, *, only_by: Optional[str] = None
    ) -> pausing.PauseApplied | pausing.PauseRefusal:
        now = self._clock()
        refusal = self._pause_refusal(worker_id, now)
        if refusal is not None:
            return refusal
        current = self.pauses.get(worker_id)
        if current is None or not current.active(now):
            return pausing.PauseApplied(None, now)
        if only_by is not None and current.paused_by != only_by:
            return pausing.PauseRefusal(pausing.PAUSE_SET_BY_ADMIN, now, current)
        del self.pauses[worker_id]
        return pausing.PauseApplied(current, now)

    async def current_pause(self, worker_id: str) -> pausing.PauseApplied:
        now = self._clock()
        current = None if worker_id in self.revoked else self.pauses.get(worker_id)
        return pausing.PauseApplied(current if current is not None and current.active(now) else None, now)

    async def expire_pauses(self) -> list[pausing.ExpiredPause]:
        now = self._clock()
        gone = [(w, s) for w, s in self.pauses.items() if not s.active(now)]
        for worker_id, _ in gone:
            del self.pauses[worker_id]
        return [pausing.ExpiredPause(w, s) for w, s in gone]

    async def expire_stale(self, now: datetime, older_than_seconds: float) -> list[str]:
        limit = now - timedelta(seconds=older_than_seconds)
        expired = [
            w
            for w, row in self.rows.items()
            if row.state in (ONLINE, PAUSED) and row.last_heartbeat_at is not None and row.last_heartbeat_at < limit
        ]
        for worker_id in expired:
            self.rows[worker_id].state = OFFLINE
            self._requeue(worker_id)
        return expired


class PostgresWorkerStateStore:
    """``WorkerStateStore`` on PostgreSQL through SQLAlchemy, run in a worker thread."""

    def __init__(
        self, database_url: str, *, clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc)
    ) -> None:
        from sqlalchemy import create_engine  # noqa: PLC0415

        from server.database import sqlalchemy_url  # noqa: PLC0415

        self._engine = create_engine(sqlalchemy_url(database_url), pool_pre_ping=True, pool_size=2, max_overflow=0)
        self._clock = clock

    async def connect(self, worker_id: str, hello: Hello, now: datetime) -> bool:
        return await asyncio.to_thread(self._connect, worker_id, hello, now)

    def _connect(self, worker_id: str, hello: Hello, now: datetime) -> bool:
        from sqlalchemy import text  # noqa: PLC0415

        with self._engine.begin() as conn:
            row = conn.execute(
                text(
                    'UPDATE "pleiades"."workers" SET state = \'online\', last_heartbeat_at = :now, '
                    "hardware = CAST(:hw AS jsonb), security = CAST(:sec AS jsonb), mode = :mode, "
                    "agent_version = :version, capabilities = CAST(:caps AS jsonb), runtimes = CAST(:runtimes AS jsonb) "
                    "WHERE id = :id AND state <> 'revoked' RETURNING id"
                ),
                {
                    "now": now,
                    "hw": json.dumps(hello.hardware),
                    "sec": json.dumps(hello.security),
                    "mode": hello.mode,
                    "version": hello.version or None,
                    "caps": json.dumps(sorted(hello.capabilities)),
                    "runtimes": json.dumps(_runtime_documents(hello)),
                    "id": worker_id,
                },
            ).first()
            if row is None:
                return False
            conn.execute(text('DELETE FROM "pleiades"."worker_models" WHERE worker_id = :id'), {"id": worker_id})
            if hello.models:
                authorized = self._authorized(conn, worker_id)
                conn.execute(text(MODEL_INSERT), _model_rows(worker_id, hello.models, authorized))
            if hello.installed is not None:  # a hello without an inventory leaves the stored one alone
                self._store_inventory(conn, worker_id, hello.installed)
        return True

    @staticmethod
    def _authorized(conn: Any, worker_id: str) -> frozenset[str]:
        """Models the owner authorized. ``worker_model_scope`` is only read here, never written."""
        from sqlalchemy import text  # noqa: PLC0415

        rows = conn.execute(
            text(
                'SELECT model FROM "pleiades"."worker_model_scope" '
                "WHERE worker_id = :id AND \"authorization\" = 'authorized'"
            ),
            {"id": worker_id},
        )
        return frozenset(r.model for r in rows)

    @staticmethod
    def _store_inventory(conn: Any, worker_id: str, installed: tuple[proto.InstalledModel, ...]) -> None:
        """Replace the stored Installed_Inventory with the reported one. Rows survive disconnection."""
        from sqlalchemy import text  # noqa: PLC0415

        conn.execute(text('DELETE FROM "pleiades"."worker_inventory" WHERE worker_id = :id'), {"id": worker_id})
        rows = [
            {"id": worker_id, "model": m.name, "runtime": "ollama", "size": m.size_bytes}
            for m in installed
            if not is_cloud_reference(m.name)
        ]
        if rows:
            conn.execute(
                text(
                    'INSERT INTO "pleiades"."worker_inventory" (worker_id, model, runtime, size_bytes) '
                    "VALUES (:id, :model, :runtime, :size) ON CONFLICT (worker_id, model, runtime) "
                    "DO UPDATE SET size_bytes = EXCLUDED.size_bytes, seen_at = now()"
                ),
                rows,
            )

    async def heartbeat(self, worker_id: str, beat: Heartbeat, now: datetime) -> bool:
        return await asyncio.to_thread(self._heartbeat, worker_id, beat, now)

    def _heartbeat(self, worker_id: str, beat: Heartbeat, now: datetime) -> bool:
        from sqlalchemy import text  # noqa: PLC0415

        with self._engine.begin() as conn:
            row = conn.execute(
                text(
                    'UPDATE "pleiades"."workers" SET last_heartbeat_at = :now, '
                    "hardware = COALESCE(CAST(:hw AS jsonb), hardware), "
                    "security = COALESCE(CAST(:sec AS jsonb), security) "
                    "WHERE id = :id AND state IN ('online', 'paused') RETURNING id"
                ),
                {
                    "now": now,
                    "hw": None if beat.hardware is None else json.dumps(beat.hardware),
                    "sec": None if beat.security is None else json.dumps(beat.security),
                    "id": worker_id,
                },
            ).first()
            if row is None:
                return False
            if beat.safety is not None and "state" in beat.safety:
                conn.execute(
                    text(
                        'UPDATE "pleiades"."workers" SET safety_state = :state, safety_updated_at = :now '
                        "WHERE id = :id"
                    ),
                    {"state": beat.safety["state"], "now": now, "id": worker_id},
                )
            if beat.loaded_models is not None:
                conn.execute(
                    text(
                        'UPDATE "pleiades"."worker_models" SET loaded = (model = ANY(:names)) WHERE worker_id = :id'
                    ),
                    {"names": sorted(beat.loaded_models), "id": worker_id},
                )
        return True

    async def snapshot(self, worker_id: str) -> Optional[WorkerSnapshot]:
        return await asyncio.to_thread(self._snapshot, worker_id)

    def _snapshot(self, worker_id: str) -> Optional[WorkerSnapshot]:
        from sqlalchemy import text  # noqa: PLC0415

        with self._engine.connect() as conn:
            row = conn.execute(
                text(
                    "SELECT id, name, state, owner_user_id::text AS owner_user_id, agent_version, capabilities, "
                    'hardware, security FROM "pleiades"."workers" WHERE id = :id'
                ),
                {"id": worker_id},
            ).first()
        if row is None:
            return None

        def document(value: Any) -> dict[str, Any]:
            parsed = json.loads(value) if isinstance(value, (str, bytes)) else value
            return dict(parsed) if isinstance(parsed, dict) else {}

        caps = json.loads(row.capabilities) if isinstance(row.capabilities, (str, bytes)) else row.capabilities
        return WorkerSnapshot(
            id=row.id, name=row.name, state=row.state, owner_user_id=row.owner_user_id or None,
            agent_version=row.agent_version, capabilities=frozenset(str(c) for c in (caps or [])),
            hardware=document(row.hardware), security=document(row.security),
        )  # fmt: skip

    async def set_paused(self, worker_id: str, paused: bool) -> None:
        await asyncio.to_thread(self._set_paused, worker_id, paused)

    def _set_paused(self, worker_id: str, paused: bool) -> None:
        from sqlalchemy import text  # noqa: PLC0415

        with self._engine.begin() as conn:
            conn.execute(
                text(
                    'UPDATE "pleiades"."workers" SET state = :state WHERE id = :id AND state IN (\'online\', \'paused\')'
                ),
                {"state": PAUSED if paused else ONLINE, "id": worker_id},
            )

    async def set_models(self, worker_id: str, models: tuple[proto.AnnouncedModel, ...]) -> None:
        await asyncio.to_thread(self._set_models, worker_id, models)

    def _set_models(self, worker_id: str, models: tuple[proto.AnnouncedModel, ...]) -> None:
        from sqlalchemy import text  # noqa: PLC0415

        with self._engine.begin() as conn:
            online = conn.execute(
                text('SELECT 1 FROM "pleiades"."workers" WHERE id = :id AND state IN (\'online\', \'paused\')'),
                {"id": worker_id},
            ).first()
            if online is None:
                return
            conn.execute(text('DELETE FROM "pleiades"."worker_models" WHERE worker_id = :id'), {"id": worker_id})
            if models:
                authorized = self._authorized(conn, worker_id)
                conn.execute(text(MODEL_INSERT), _model_rows(worker_id, models, authorized))

    async def disconnect(self, worker_id: str) -> int:
        return await asyncio.to_thread(self._disconnect, worker_id)

    def _disconnect(self, worker_id: str) -> int:
        from sqlalchemy import text  # noqa: PLC0415

        with self._engine.begin() as conn:
            conn.execute(
                text('UPDATE "pleiades"."workers" SET state = \'offline\' WHERE id = :id AND state <> \'revoked\''),
                {"id": worker_id},
            )
            return self._requeue(conn, [worker_id])

    def _requeue(self, conn: Any, worker_ids: list[str]) -> int:
        """Apply the retry rule to the active jobs of these workers (the failure is ``worker_lost``)."""
        from sqlalchemy import text  # noqa: PLC0415

        result = conn.execute(
            text(retry.requeue_sql("worker_id = ANY(:ids) AND state IN ('leased', 'running')")),
            {"ids": worker_ids, "now": self._clock(), "code": retry.WORKER_LOST},
        )
        return result.rowcount

    async def start_pause(
        self, worker_id: str, duration_seconds: int, paused_by: str
    ) -> pausing.PauseApplied | pausing.PauseRefusal:
        return await asyncio.to_thread(self._start_pause, worker_id, duration_seconds, paused_by)

    def _start_pause(
        self, worker_id: str, duration_seconds: int, paused_by: str
    ) -> pausing.PauseApplied | pausing.PauseRefusal:
        from sqlalchemy import text  # noqa: PLC0415

        with self._engine.begin() as conn:
            row = conn.execute(
                text(
                    'UPDATE "pleiades"."workers" SET pause_started_at = now(), pause_duration_seconds = :d, '
                    "paused_until = now() + make_interval(secs => CAST(:d AS double precision)), paused_by = :by "
                    "WHERE id = :id AND state <> 'revoked' AND (paused_until IS NULL OR paused_until <= now()) "
                    f"RETURNING {pausing.PAUSE_COLUMNS_SQL}, now() AS server_time"
                ),
                {"d": duration_seconds, "by": paused_by, "id": worker_id},
            ).first()
            if row is not None:
                return pausing.PauseApplied(pausing.pause_state_from_row(row._mapping), row.server_time)
            existing = conn.execute(
                text(f'SELECT state, {pausing.PAUSE_COLUMNS_SQL}, now() AS server_time FROM "pleiades"."workers" WHERE id = :id'),
                {"id": worker_id},
            ).first()
        if existing is None:
            return pausing.PauseRefusal(pausing.WORKER_NOT_FOUND, self._clock())
        if existing.state == "revoked":
            return pausing.PauseRefusal(pausing.WORKER_REVOKED, existing.server_time)
        return pausing.PauseRefusal(pausing.ALREADY_PAUSED, existing.server_time, pausing.pause_state_from_row(existing._mapping))

    async def end_pause(
        self, worker_id: str, *, only_by: Optional[str] = None
    ) -> pausing.PauseApplied | pausing.PauseRefusal:
        return await asyncio.to_thread(self._end_pause, worker_id, only_by)

    def _end_pause(self, worker_id: str, only_by: Optional[str]) -> pausing.PauseApplied | pausing.PauseRefusal:
        from sqlalchemy import text  # noqa: PLC0415

        with self._engine.begin() as conn:
            row = conn.execute(
                text(
                    f'SELECT state, {pausing.PAUSE_COLUMNS_SQL}, now() AS server_time FROM "pleiades"."workers" '
                    "WHERE id = :id FOR UPDATE"
                ),
                {"id": worker_id},
            ).first()
            if row is None:
                return pausing.PauseRefusal(pausing.WORKER_NOT_FOUND, self._clock())
            if row.state == "revoked":
                return pausing.PauseRefusal(pausing.WORKER_REVOKED, row.server_time)
            current = pausing.pause_state_from_row(row._mapping)
            if current is None or not current.active(row.server_time):
                return pausing.PauseApplied(None, row.server_time)
            if only_by is not None and current.paused_by != only_by:
                return pausing.PauseRefusal(pausing.PAUSE_SET_BY_ADMIN, row.server_time, current)
            conn.execute(
                text(
                    'UPDATE "pleiades"."workers" SET pause_started_at = NULL, pause_duration_seconds = NULL, '
                    "paused_until = NULL, paused_by = NULL WHERE id = :id"
                ),
                {"id": worker_id},
            )
        return pausing.PauseApplied(current, row.server_time)

    async def current_pause(self, worker_id: str) -> pausing.PauseApplied:
        return await asyncio.to_thread(self._current_pause, worker_id)

    def _current_pause(self, worker_id: str) -> pausing.PauseApplied:
        from sqlalchemy import text  # noqa: PLC0415

        with self._engine.connect() as conn:
            row = conn.execute(
                text(
                    f'SELECT state, {pausing.PAUSE_COLUMNS_SQL}, now() AS server_time FROM "pleiades"."workers" WHERE id = :id'
                ),
                {"id": worker_id},
            ).first()
        if row is None:
            return pausing.PauseApplied(None, self._clock())
        current = None if row.state == "revoked" else pausing.pause_state_from_row(row._mapping)
        return pausing.PauseApplied(current if current is not None and current.active(row.server_time) else None, row.server_time)

    async def expire_pauses(self) -> list[pausing.ExpiredPause]:
        return await asyncio.to_thread(self._expire_pauses)

    def _expire_pauses(self) -> list[pausing.ExpiredPause]:
        from sqlalchemy import text  # noqa: PLC0415

        with self._engine.begin() as conn:
            rows = conn.execute(
                text(
                    'WITH old AS (SELECT id, pause_started_at, pause_duration_seconds, paused_until, paused_by '
                    'FROM "pleiades"."workers" WHERE paused_until <= now() FOR UPDATE) '
                    'UPDATE "pleiades"."workers" w SET pause_started_at = NULL, pause_duration_seconds = NULL, '
                    "paused_until = NULL, paused_by = NULL FROM old WHERE w.id = old.id "
                    "RETURNING old.id AS worker_id, old.pause_started_at, old.pause_duration_seconds, old.paused_until, old.paused_by"
                )
            ).all()
        expired = [(r.worker_id, pausing.pause_state_from_row(r._mapping)) for r in rows]
        return [pausing.ExpiredPause(worker_id, state) for worker_id, state in expired if state is not None]

    async def expire_stale(self, now: datetime, older_than_seconds: float) -> list[str]:
        return await asyncio.to_thread(self._expire_stale, now, older_than_seconds)

    def _expire_stale(self, now: datetime, older_than_seconds: float) -> list[str]:
        from sqlalchemy import text  # noqa: PLC0415

        with self._engine.begin() as conn:
            rows = conn.execute(
                text(
                    'UPDATE "pleiades"."workers" SET state = \'offline\' '
                    "WHERE state IN ('online', 'paused') AND last_heartbeat_at < :limit RETURNING id"
                ),
                {"limit": now - timedelta(seconds=older_than_seconds)},
            ).all()
            ids = [r.id for r in rows]
            if ids:
                self._requeue(conn, ids)
        return ids


# --- hub ---------------------------------------------------------------------------------


class ModelOperationHandler(Protocol):
    """What the hub calls for Model_Operations. ``ModelPushService`` implements it."""

    async def on_progress(self, worker_id: str, progress: proto.ModelPushProgress) -> None: ...

    async def on_push_result(self, worker_id: str, result: proto.ModelPushResult) -> None: ...

    async def on_remove_result(self, worker_id: str, result: proto.ModelRemoveResult) -> None: ...

    async def on_worker_connected(self, worker_id: str) -> None: ...

    async def on_worker_disconnected(self, worker_id: str) -> None: ...

    async def on_boot(self) -> None: ...

    async def sweep(self, now: datetime) -> None: ...


class AgentUpdateHandler(Protocol):
    """What the hub calls for the Auto_Update of the Worker_Agent. ``AgentUpdateService`` implements it."""

    async def on_update_status(
        self, worker_id: str, agent_version: Optional[str], status: proto.AgentUpdateStatus
    ) -> None: ...

    async def on_worker_connected(self, worker_id: str, agent_version: Optional[str]) -> None: ...


class _Session:
    """One open connection. Sends are serialized, because a WebSocket accepts one send at a time."""

    def __init__(self, worker: WorkerIdentity, websocket: WebSocket) -> None:
        self.worker = worker
        self.websocket = websocket
        self.capacity = 0
        self.send_lock = asyncio.Lock()

    async def send(self, message: Mapping[str, Any]) -> None:
        async with self.send_lock:
            await self.websocket.send_text(json.dumps(message))

    async def close(self, code: int, reason: str = "") -> None:
        try:
            await self.websocket.close(code=code, reason=reason)
        except Exception:  # noqa: BLE001 - the peer may be gone already
            pass


class WorkerHub:
    def __init__(
        self,
        registry: WorkerRegistry,
        store: WorkerStateStore,
        *,
        heartbeat_interval: float = DEFAULT_HEARTBEAT_SECONDS,
        policy_provider: Optional[PolicyProvider] = None,
        on_announce: Optional[Callable[[Hello], Awaitable[None]]] = None,
        on_change: Optional[ChangeCallback] = None,
        on_benchmark: Optional[Callable[[str, BenchmarkResult], Awaitable[None]]] = None,
        allocation_provider: Optional[PolicyProvider] = None,
        on_allocation_result: Optional[Callable[[str, tuple[proto.AllocationOutcome, ...]], Awaitable[None]]] = None,
        audit: AuditSink = log_sink,
        clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
        hello_timeout: float = HELLO_TIMEOUT_SECONDS,
        fit: Any = None,
        safety_events: Any = None,
    ) -> None:
        # ``fit``: a ``FitService``. Without it the hub stores and sends no Fit_Status.
        self._fit = fit
        # ``safety_events``: a ``SafetyEventStore``. Without it ``safety_event`` messages are accepted and dropped.
        self._safety_events = safety_events
        self._registry = registry
        self._store = store
        self.heartbeat_interval = float(heartbeat_interval)
        self._policy_provider = policy_provider
        self._on_announce = on_announce
        self._on_change = on_change
        self._on_benchmark = on_benchmark
        self._allocation_provider = allocation_provider
        self._on_allocation_result = on_allocation_result
        self._hellos: dict[str, Hello] = {}
        self._audit = audit
        self._clock = clock
        self._hello_timeout = hello_timeout
        self._sessions: dict[str, _Session] = {}
        self._listeners: list[JobListener] = []
        self._model_ops: Optional[ModelOperationHandler] = None
        self._agent_updates: Optional[AgentUpdateHandler] = None
        self._installed: dict[str, dict[str, Optional[int]]] = {}  # worker id -> Installed_Inventory (name -> size)

    # -- model operations --

    def attach_model_operations(self, handler: "ModelOperationHandler") -> None:
        """Give the hub the object that owns Model_Operations (it receives progress, results and connection changes)."""
        self._model_ops = handler

    async def _model_call(self, name: str, *args: Any) -> None:
        """Call a handler method. A failure is logged and never drops the worker connection."""
        if self._model_ops is None:
            return
        try:
            await getattr(self._model_ops, name)(*args)
        except Exception:  # noqa: BLE001
            logger.exception("model operation handler %s failed", name)

    def attach_agent_updates(self, handler: "AgentUpdateHandler") -> None:
        """Give the hub the object that records ``agent_update_status`` messages and ends attempts on ``hello``."""
        self._agent_updates = handler

    async def _update_call(self, name: str, worker_id: str, *args: Any) -> None:
        """Call an Auto_Update handler with the worker's Agent_Version. A failure is logged, never fatal."""
        if self._agent_updates is None:
            return
        hello = self._hellos.get(worker_id)
        version = (hello.version or None) if hello is not None else None
        try:
            if name == "on_update_status":
                await self._agent_updates.on_update_status(worker_id, version, *args)
            else:
                await self._agent_updates.on_worker_connected(worker_id, version)
        except Exception:  # noqa: BLE001
            logger.exception("agent update handler %s failed", name)

    def is_connected(self, worker_id: str) -> bool:
        return worker_id in self._sessions

    def runtimes_of(self, worker_id: str) -> frozenset[str]:
        """Runtimes the connected worker announced in ``hello`` (empty when it is not connected)."""
        hello = self._hellos.get(worker_id)
        return frozenset(hello.runtimes) if hello is not None else frozenset()

    def installed_models(self, worker_id: str) -> Optional[frozenset[str]]:
        """The Installed_Inventory of a connected worker, or ``None`` when it is unknown.

        It is what the worker reported (``hello.installed`` or the ``installed`` of an operation result). A
        worker that reported none is taken to hold the Ollama models it announced.
        """
        known = self._installed.get(worker_id)
        if known is not None:
            return frozenset(known)
        hello = self._hellos.get(worker_id)
        if hello is None:
            return None
        return frozenset(m.name for m in hello.models if m.runtime == "ollama")

    def installed_inventory(self, worker_id: str) -> Optional[dict[str, Optional[int]]]:
        """Installed model names with their sizes in bytes, or ``None`` when the worker reported no inventory."""
        known = self._installed.get(worker_id)
        return None if known is None else dict(known)

    async def send_pause_state(self, worker_id: str) -> bool:
        """Send the current Pause_State to a connected worker. ``False`` when it is not connected."""
        if worker_id not in self._sessions:
            return False
        current = await self._store.current_pause(worker_id)
        return await self.send(
            worker_id, {"type": proto.PAUSE_STATE, **pausing.pause_state_message(current.state, current.server_time)}
        )

    async def pause_changed(self, worker_id: str) -> None:
        """A Pause_State changed: tell the worker and refresh the catalog, which does not count a paused worker."""
        try:
            await self.send_pause_state(worker_id)
        except Exception:  # noqa: BLE001 - the state is stored; the worker gets it at its next connection
            logger.exception("pause state could not be sent to worker %s", worker_id)
        await self._changed()

    async def sweep_pauses(self) -> list[str]:
        """End every Timed_Pause whose deadline has passed, whether the worker is connected or not."""
        expired = await self._store.expire_pauses()
        for item in expired:
            await self._audit(
                AuditEvent(
                    "system", "worker.pause_expired", item.worker_id, "", "success",
                    {"paused_by": item.state.paused_by, "duration_seconds": item.state.duration_seconds},
                )  # fmt: skip
            )
            await self.pause_changed(item.worker_id)
        return [item.worker_id for item in expired]

    async def drop_worker(self, worker_id: str) -> bool:
        """Close the connection of a worker whose token was revoked. ``False`` when it was not connected."""
        session = self._sessions.get(worker_id)
        if session is None:
            return False
        await session.close(CLOSE_ENROLL_AGAIN, ENROLL_AGAIN)
        return True

    async def rotate_token(
        self, worker_id: str, *, overlap: Optional[timedelta] = None, expires_in: Optional[timedelta] = None
    ) -> Optional[Rotation]:
        """Rotate the Worker_Token of a connected worker and send the new one in a ``token_rotate`` message.

        ``None`` (and nothing changed) when the worker is not connected, is revoked, or the message could not be
        sent: the token exists only in that message, so a rotation nobody received is undone. The caller audits
        and must never log ``Rotation.token``.
        """
        session = self._sessions.get(worker_id)
        if session is None:
            return None
        rotation = await self._registry.rotate(worker_id, overlap=overlap, expires_in=expires_in)
        if rotation is None:
            return None
        message = proto.token_rotate_message(
            rotation.token,
            rotation.overlap_ends_at.isoformat(),
            rotation.expires_at.isoformat() if rotation.expires_at else None,
        )
        try:
            await session.send(message)
        except Exception:  # noqa: BLE001 - the peer may be gone
            await self._registry.cancel_rotation(rotation)
            return None
        return rotation

    def _remember_inventory(self, worker_id: str, installed: Optional[tuple[proto.InstalledModel, ...]]) -> None:
        if installed is None:
            return
        self._installed[worker_id] = {m.name: m.size_bytes for m in installed if not is_cloud_reference(m.name)}

    def _change_inventory(self, worker_id: str, model: str, *, present: bool, size_bytes: Optional[int] = None) -> None:
        """A result without an inventory: apply its one change to what is known."""
        known = self._installed.get(worker_id)
        if known is None:
            names = self.installed_models(worker_id) or frozenset()
            known = self._installed[worker_id] = {name: None for name in names}
        if present:
            known[model] = size_bytes
        else:
            known.pop(model, None)

    async def send_model_push(
        self, worker_id: str, model: str, mirror: Optional[str] = None, artifact: Optional[Mapping[str, Any]] = None,
        llamacpp: Optional[Mapping[str, Any]] = None,
    ) -> bool:
        """Tell a worker to download ``model``. ``mirror`` is the Gateway's Registry_Mirror host, never a request value.
        ``artifact`` is what the Gateway resolved for a GGUF model (revision, file, SHA-256, size); ``llamacpp`` is the
        build and server defaults of its profile."""
        return await self.send(worker_id, proto.model_push_message(model, mirror, artifact, llamacpp))

    async def send_model_push_cancel(self, worker_id: str, model: str) -> bool:
        return await self.send(worker_id, proto.model_push_cancel_message(model))

    async def send_model_remove(self, worker_id: str, model: str) -> bool:
        return await self.send(worker_id, proto.model_remove_message(model))

    # -- state --

    @property
    def stale_after_seconds(self) -> float:
        """Three heartbeat intervals."""
        return MISSED_INTERVALS * self.heartbeat_interval

    def connected(self) -> list[str]:
        return sorted(self._sessions)

    def capacity(self, worker_id: str) -> int:
        """Jobs the worker accepts now, from its last ``ready``. ``0`` when paused or not connected."""
        session = self._sessions.get(worker_id)
        return session.capacity if session is not None else 0

    def add_job_listener(self, listener: JobListener) -> None:
        """Call ``listener(event)`` for every ``chunk``, ``done``, ``error`` and ``preempted`` message."""
        self._listeners.append(listener)

    async def send(self, worker_id: str, message: Mapping[str, Any]) -> bool:
        """Send a server message (``assign``, ``cancel``, ``preempt``, ``policy``). ``False`` when the worker is not connected."""
        session = self._sessions.get(worker_id)
        if session is None:
            return False
        try:
            await session.send(message)
        except Exception:  # noqa: BLE001 - a broken connection ends in its own handler
            logger.warning("send to worker %s failed", worker_id)
            return False
        return True

    async def request_benchmark(self, worker_id: str, model: str) -> bool:
        """Ask a worker to measure ``model``. It runs when the worker has no job. ``False`` when it is not connected."""
        return await self.send(worker_id, {"type": proto.BENCHMARK, "model": model})

    async def send_allocation(self, worker_id: str) -> bool:
        """Send the active model allocations of one worker. ``False`` when it is not connected or has no provider."""
        session = self._sessions.get(worker_id)
        if session is None or self._allocation_provider is None:
            return False
        try:
            body = await self._allocation_provider(session.worker)
        except Exception:  # noqa: BLE001
            logger.exception("allocation could not be built")
            return False
        return await self.send(worker_id, {"type": proto.ALLOCATION, **body})

    async def broadcast_policy(self) -> None:
        """Send the current model policy to every connected worker."""
        for session in list(self._sessions.values()):
            await self._send_policy(session)

    async def _send_policy(self, session: _Session) -> None:
        if self._policy_provider is None:
            return
        try:
            body = await self._policy_provider(session.worker)
        except Exception:  # noqa: BLE001
            logger.exception("policy could not be built")
            return
        try:
            await session.send({"type": proto.POLICY, **body})
        except Exception:  # noqa: BLE001
            logger.warning("policy could not be sent to worker %s", session.worker.id)

    async def send_model_fit(self, worker_id: str, *, refresh: bool = True) -> bool:
        """Recompute the Fit_Status of the worker's models and send ``model_fit``. ``False`` when nothing was sent."""
        if self._fit is None or worker_id not in self._sessions:
            return False
        try:
            rows = await (self._fit.refresh(worker_id) if refresh else self._fit.list_for(worker_id))
        except Exception:  # noqa: BLE001 - a fit failure must not drop the worker
            logger.exception("fit status of worker %s could not be computed", worker_id)
            return False
        usable = next((r.usable_gb for r in rows if r.usable_gb is not None), 0.0)
        models = [{"model": r.model, "required_gb": r.required_gb, "status": r.status} for r in rows]
        return await self.send(worker_id, proto.model_fit_message(usable, models))

    async def _check_residency(self, worker_id: str, loaded: tuple[proto.LoadedModel, ...]) -> None:
        """A model with part of its weights in RAM (residency < 1) becomes ``offloaded``."""
        if self._fit is None:
            return
        changed = False
        for item in loaded:
            if item.size_bytes <= 0:
                continue
            residency = item.size_vram_bytes / item.size_bytes
            if residency < 1:
                try:
                    changed = await self._fit.mark_offloaded(worker_id, item.name, residency) or changed
                except Exception:  # noqa: BLE001
                    logger.exception("offloaded model of worker %s could not be stored", worker_id)
        if changed:
            await self.send_model_fit(worker_id, refresh=False)

    async def _changed(self) -> None:
        if self._on_change is None:
            return
        try:
            await self._on_change()
        except Exception:  # noqa: BLE001
            logger.exception("worker change callback failed")

    # -- liveness --

    async def sweep(self) -> list[str]:
        """Mark workers without a heartbeat for three intervals as unavailable and requeue their jobs."""
        expired = await self._store.expire_stale(self._clock(), self.stale_after_seconds)
        for worker_id in expired:
            logger.warning("worker %s missed %d heartbeats", worker_id, MISSED_INTERVALS)
            session = self._sessions.get(worker_id)
            if session is not None:
                await session.close(CLOSE_STALE, "heartbeat timeout")
            else:
                await self._model_call("on_worker_disconnected", worker_id)
        if expired:
            await self._changed()
        await self._close_expired_tokens()
        await self._model_call("sweep", self._clock())
        return expired

    async def _close_expired_tokens(self) -> None:
        """Close the connections whose Worker_Token expired while they were open (and has no valid successor)."""
        for worker_id, session in list(self._sessions.items()):
            try:
                usable = await self._registry.token_usable(worker_id)
            except Exception:  # noqa: BLE001 - a store failure must not drop the worker
                logger.exception("token expiry check failed")
                continue
            if not usable:
                logger.warning("worker %s token expired or revoked: closing", worker_id)
                await session.close(CLOSE_ENROLL_AGAIN, ENROLL_AGAIN)

    async def run(self) -> None:
        """Sweep every heartbeat interval until cancelled. The first thing it does is the boot sweep of Model_Operations."""
        await self._model_call("on_boot")
        await asyncio.gather(self._liveness_loop(), self._pause_loop())

    async def _liveness_loop(self) -> None:
        while True:
            try:
                await self.sweep()
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001
                logger.exception("worker sweep failed")
            await asyncio.sleep(self.heartbeat_interval)

    async def _pause_loop(self) -> None:
        while True:
            try:
                await self.sweep_pauses()
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001
                logger.exception("pause sweep failed")
            await asyncio.sleep(min(PAUSE_SWEEP_SECONDS, self.heartbeat_interval))

    # -- connection --

    async def serve(self, websocket: WebSocket) -> None:
        """Handle one connection until it ends."""
        token = bearer_token(websocket)
        worker = await self._registry.authenticate(token)
        if worker is None:
            if token is not None and token.startswith(TOKEN_PREFIX):
                # A Worker_Token that is expired, revoked, rotated away or unknown will never work again.
                await websocket.accept()
                await self._audit(
                    AuditEvent("worker", "worker.connect", "-", _origin(websocket), "refused", {"code": "token_rejected"})
                )
                await websocket.close(code=CLOSE_ENROLL_AGAIN, reason=ENROLL_AGAIN)
                return
            # Closing before accept answers the upgrade with 403.
            await websocket.close(code=CLOSE_POLICY)
            return
        await websocket.accept()
        session = _Session(worker, websocket)
        registered = False
        try:
            try:
                hello = await self._receive_hello(session)
            except ProtocolError as exc:
                await session.close(CLOSE_POLICY, str(exc)[:100])
                return
            if hello is None:
                return
            hello = self._without_cloud(hello, session.worker.id)
            missing = proto.missing_capabilities(hello)
            if missing:
                # The only provision for an older build: refuse it, name the Agent_Version, store nothing.
                logger.warning(
                    "worker %s refused: %s", worker.id, proto.agent_too_old_reason(hello)
                    + " missing=" + ",".join(missing),
                )  # fmt: skip
                await self._audit(
                    AuditEvent(
                        worker.owner_user_id or "worker", "worker.connect", worker.id, _origin(websocket), "refused",
                        {"code": proto.ERROR_AGENT_TOO_OLD, "agent_version": hello.version or "unknown"},
                    )  # fmt: skip
                )
                await session.close(CLOSE_POLICY, proto.agent_too_old_reason(hello))
                return
            previous = self._sessions.get(worker.id)
            if previous is not None:
                # A new connection means the worker restarted: it knows nothing about its old jobs.
                del self._sessions[worker.id]
                await previous.close(CLOSE_REPLACED, "replaced by a new connection")
                await self._store.disconnect(worker.id)
                await self._model_call("on_worker_disconnected", worker.id)
            if not await self._store.connect(worker.id, hello, self._clock()):
                await session.close(CLOSE_ENROLL_AGAIN, ENROLL_AGAIN)
                return
            if worker.uses_next_token and await self._registry.promote(worker):
                # The worker saved the new token and used it: the old one stops working.
                await self._audit(
                    AuditEvent(worker.owner_user_id or "worker", "worker.token_promote", worker.id, _origin(websocket), "success")
                )
            self._sessions[worker.id] = session
            registered = True
            self._installed.pop(worker.id, None)
            self._remember_inventory(worker.id, hello.installed)
            # No jobs until the worker says how many it accepts (`ready`).
            await self._store.set_paused(worker.id, True)
            await self._announce(hello, worker.id)
            await self._audit(AuditEvent(worker.owner_user_id or "worker", "worker.connect", worker.id, _origin(websocket), "success"))
            self._hellos[worker.id] = hello
            await self._send_policy(session)
            await self.send_allocation(worker.id)
            await self.send_model_fit(worker.id)
            await self.send_pause_state(worker.id)
            await self._changed()
            await self._model_call("on_worker_connected", worker.id)
            await self._update_call("on_worker_connected", worker.id)
            await self._loop(session)
        except WebSocketDisconnect:
            pass
        except ProtocolError as exc:
            logger.warning("worker %s sent an invalid message: %s", worker.id, exc)
            await session.close(CLOSE_POLICY, str(exc)[:100])
        except Exception:  # noqa: BLE001
            logger.exception("worker connection failed")
            await session.close(1011)
        finally:
            if registered and self._sessions.get(worker.id) is session:
                del self._sessions[worker.id]
                self._hellos.pop(worker.id, None)
                self._installed.pop(worker.id, None)
                requeued = await self._store.disconnect(worker.id)
                logger.info("worker %s disconnected, %d jobs requeued", worker.id, requeued)
                await self._model_call("on_worker_disconnected", worker.id)
                await self._changed()

    async def _receive_hello(self, session: _Session) -> Optional[Hello]:
        try:
            raw = await asyncio.wait_for(session.websocket.receive_text(), self._hello_timeout)
        except asyncio.TimeoutError:
            await session.close(CLOSE_POLICY, "hello timeout")
            return None
        except WebSocketDisconnect:
            return None
        message = proto.parse_message(raw)
        if message["type"] != proto.HELLO:
            raise ProtocolError("the first message must be hello")
        hello = proto.parse_hello(message)
        if hello.worker_id is not None and hello.worker_id != session.worker.id:
            raise ProtocolError("worker_id does not match the token")
        return hello

    @staticmethod
    def _filter_cloud(
        models: tuple[proto.AnnouncedModel, ...], worker_id: str
    ) -> tuple[proto.AnnouncedModel, ...]:
        """Drop cloud models; log only how many, never the names."""
        kept, dropped = drop_cloud_models(models)
        if dropped:
            logger.info("worker %s: dropped %d cloud models from its announcement", worker_id, dropped)
        return kept

    def _without_cloud(self, hello: Hello, worker_id: str) -> Hello:
        return replace(hello, models=self._filter_cloud(hello.models, worker_id))

    async def _announce(self, hello: Hello, worker_id: str) -> None:
        if self._on_announce is None:
            return
        try:
            await self._on_announce(replace(hello, worker_id=worker_id))
        except Exception:  # noqa: BLE001 - a catalog failure must not drop the worker
            logger.exception("model announcement failed")

    async def _loop(self, session: _Session) -> None:
        worker_id = session.worker.id
        while True:
            message = proto.parse_message(await session.websocket.receive_text())
            kind = message["type"]
            if kind == proto.HEARTBEAT:
                beat = proto.parse_heartbeat(message)
                if not await self._store.heartbeat(worker_id, beat, self._clock()):
                    await session.close(CLOSE_STALE, "worker is not online")
                    return
                if beat.loaded:
                    await self._check_residency(worker_id, beat.loaded)
            elif kind == proto.READY:
                session.capacity = proto.parse_ready(message)
                # A busy worker (no free slot) stays online, so its models stay listed in /v1/models.
                await self._store.set_paused(worker_id, proto.ready_paused(message))
                await self._changed()
            elif kind in proto.JOB_EVENT_TYPES:
                await self._dispatch(proto.parse_job_event(message, worker_id))
            elif kind == proto.BENCHMARK_RESULT:
                await self._benchmark_result(worker_id, proto.parse_benchmark_result(message))
            elif kind == proto.MODELS:
                await self._models_changed(worker_id, proto.parse_models(message))
            elif kind == proto.ALLOCATION_RESULT:
                await self._allocation_result(worker_id, proto.parse_allocation_result(message))
            elif kind == proto.MODEL_PUSH_PROGRESS:
                await self._model_call("on_progress", worker_id, proto.parse_model_push_progress(message))
            elif kind == proto.MODEL_PUSH_RESULT:
                result = proto.parse_model_push_result(message)
                self._remember_inventory(worker_id, result.installed)
                if result.status == "completed" and result.installed is None:
                    self._change_inventory(worker_id, result.model, present=True, size_bytes=result.size_bytes)
                await self._model_call("on_push_result", worker_id, result)
            elif kind == proto.MODEL_REMOVE_RESULT:
                removed = proto.parse_model_remove_result(message)
                self._remember_inventory(worker_id, removed.installed)
                if removed.status == "completed" and removed.installed is None:
                    self._change_inventory(worker_id, removed.model, present=False)
                await self._model_call("on_remove_result", worker_id, removed)
            elif kind == proto.AGENT_UPDATE_STATUS:
                await self._update_call("on_update_status", worker_id, proto.parse_agent_update_status(message))
            elif kind == proto.SAFETY_EVENT:
                await self._safety_event(worker_id, proto.parse_safety_event(message))
            elif kind == proto.HELLO:
                raise ProtocolError("hello was already received")
            else:
                logger.debug("worker %s sent an unknown message type", worker_id)

    async def _safety_event(self, worker_id: str, event: proto.SafetyEvent) -> None:
        if self._safety_events is None:
            return
        try:
            await self._safety_events.record(worker_id, event, self._clock())
        except Exception:  # noqa: BLE001 - a storage failure must not drop the worker
            logger.exception("safety event could not be stored")

    async def _models_changed(self, worker_id: str, models: tuple[proto.AnnouncedModel, ...]) -> None:
        """The worker applied an allocation: store its new models and refresh the catalog and the router."""
        models = self._filter_cloud(models, worker_id)
        await self._store.set_models(worker_id, models)
        hello = self._hellos.get(worker_id)
        if hello is not None:
            hello = replace(hello, models=models)
            self._hellos[worker_id] = hello
            await self._announce(hello, worker_id)
        await self.send_model_fit(worker_id)
        await self._changed()

    async def _allocation_result(self, worker_id: str, outcomes: tuple[proto.AllocationOutcome, ...]) -> None:
        failed = [o for o in outcomes if o.status != "ready"]
        if failed:
            logger.warning("worker %s could not apply %d allocated models", worker_id, len(failed))
        if self._on_allocation_result is None:
            return
        try:
            await self._on_allocation_result(worker_id, outcomes)
        except Exception:  # noqa: BLE001
            logger.exception("allocation result could not be handled")

    async def _benchmark_result(self, worker_id: str, result: BenchmarkResult) -> None:
        if self._on_benchmark is None:
            return
        try:
            await self._on_benchmark(worker_id, result)
        except Exception:  # noqa: BLE001 - a storage failure must not drop the worker
            logger.exception("benchmark result could not be stored")

    async def _dispatch(self, event: JobEvent) -> None:
        for listener in self._listeners:
            try:
                await listener(event)
            except Exception:  # noqa: BLE001 - one listener must not break the others or the connection
                logger.exception("job listener failed")


def _origin(websocket: WebSocket) -> str:
    return websocket.client.host if websocket.client else ""


# --- wiring ------------------------------------------------------------------------------


def auto_update_enabled_from_env(env: Optional[Mapping[str, str]] = None) -> bool:
    """Fleet switch of the Auto_Update (``PLEIADES_AUTO_UPDATE``, default on)."""
    env = os.environ if env is None else env
    return (env.get("PLEIADES_AUTO_UPDATE") or "").strip().lower() not in ("0", "false", "no", "off")


def _seconds_from_env(name: str, env: Optional[Mapping[str, str]], low: int, high: int) -> Optional[int]:
    """A whole number of seconds from the environment, or ``None`` (unset, not a number, or out of ``low..high``)."""
    env = os.environ if env is None else env
    raw = (env.get(name) or "").strip()
    if not raw.isascii() or not raw.isdigit():
        return None
    value = int(raw)
    return value if low <= value <= high else None


def update_check_seconds_from_env(env: Optional[Mapping[str, str]] = None) -> Optional[int]:
    """How often an agent reads the Bundle_Manifest (``PLEIADES_AUTO_UPDATE_CHECK_SECONDS``, 60 s to 7 days)."""
    return _seconds_from_env("PLEIADES_AUTO_UPDATE_CHECK_SECONDS", env, 60, 7 * 86400)


def update_bound_seconds_from_env(env: Optional[Mapping[str, str]] = None) -> Optional[int]:
    """How long an updated agent may take to connect (``PLEIADES_AUTO_UPDATE_BOUND_SECONDS``, 60 s to 1 hour)."""
    return _seconds_from_env("PLEIADES_AUTO_UPDATE_BOUND_SECONDS", env, 60, 3600)


def catalog_policy_provider(
    catalog: Any,
    *,
    registry_mirror: Optional[str] = None,
    auto_update_enabled: bool = True,
    update_check_seconds: Optional[int] = None,
    update_bound_seconds: Optional[int] = None,
    safety: Optional[Mapping[str, Any]] = None,
) -> PolicyProvider:
    """``policy`` body from a ``CatalogService``: the state and limits of every model.

    ``registry_mirror`` (a host name, never a credential), ``auto_update_enabled``, the two Auto_Update timings and
    the ``safety`` settings object are sent to every worker.
    """

    async def provide(worker: WorkerIdentity) -> dict[str, Any]:  # noqa: ARG001
        return proto.policy_body(
            [
                {
                    "model": e.model,
                    "state": e.state.value,
                    "max_input_tokens": e.max_input_tokens,
                    "max_output_tokens": e.max_output_tokens,
                    "timeout_seconds": e.timeout_seconds,
                }
                for e in await catalog.list_models()
            ],
            registry_mirror=registry_mirror,
            auto_update_enabled=auto_update_enabled,
            update_check_seconds=update_check_seconds,
            update_bound_seconds=update_bound_seconds,
            safety=safety,
        )

    return provide


def catalog_announcer(
    catalog: Any, owner_of: Optional[Callable[[str], Awaitable[Optional[str]]]] = None
) -> Callable[[Hello], Awaitable[None]]:
    """Register every announced model in the catalog. An unknown model becomes ``pending_approval``.

    ``owner_of(worker_id)`` gives the ``owner_user_id`` of a Personal_Worker, whose announcements become Model_Requests.
    The hub sets ``hello.worker_id`` to the authenticated worker before it calls the announcer.
    """

    async def announce(hello: Hello) -> None:
        for model in hello.models:
            await catalog.announce(
                model.name,
                model.runtime,
                family=model.family,
                size_b=model.size_b,
                quantization=model.quantization,
                context_window=model.context_window,
                capabilities=model.capabilities,
                vram_gb=model.vram_gb,
                size_bytes=model.size_bytes,
                worker_id=hello.worker_id,
                owner_user_id=await owner_of(hello.worker_id) if owner_of and hello.worker_id else None,
            )

    return announce


def build_router(hub: WorkerHub) -> APIRouter:
    router = APIRouter(tags=["pleiades"])

    @router.websocket(WS_PATH)
    async def worker_ws(websocket: WebSocket) -> None:
        await hub.serve(websocket)

    return router


__all__ = [
    "WS_PATH",
    "MemoryWorkerStateStore",
    "PostgresWorkerStateStore",
    "WorkerHub",
    "build_router",
    "catalog_announcer",
    "auto_update_enabled_from_env",
    "update_bound_seconds_from_env",
    "update_check_seconds_from_env",
    "catalog_policy_provider",
    "heartbeat_seconds",
]

