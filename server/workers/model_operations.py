"""Persistence of Model_Operations (table ``pleiades.model_operations``).

One row is one Model_Push or Model_Removal. The store keeps no rules: the transition table is
``server.workers.model_push.next_operation_state`` and the orchestration is ``ModelPushService``. The store only
guarantees what a database must: at most one Active_Push per worker (``begin_push`` is atomic), a finished row
never changes again (``save`` refuses to rewrite it), and a worker keeps its latest finished rows.

A Model_Operation holds no token, registration code or registry credential: only the worker, the Admin, the model
reference, the state, the progress, the warning codes and the result code.
"""

from __future__ import annotations

import asyncio
import json
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Optional, Protocol, Sequence

KIND_PUSH = "push"
KIND_REMOVAL = "removal"

ACTIVE_PUSH_STATES: frozenset[str] = frozenset({"requested", "downloading", "interrupted"})
FINISHED_STATES: frozenset[str] = frozenset({"preflight_refused", "completed", "failed", "cancelled"})
KEEP_FINISHED = 50


@dataclass(frozen=True)
class ModelOperation:
    id: int
    worker_id: str
    kind: str
    model: str
    requested_by: str
    state: str
    started_at: datetime
    result_code: Optional[str] = None
    bytes_done: Optional[int] = None
    bytes_total: Optional[int] = None
    warnings: tuple[str, ...] = ()
    override: bool = False
    retries: int = 0
    finished_at: Optional[datetime] = None
    progress_at: Optional[datetime] = None
    interrupted_at: Optional[datetime] = None

    @property
    def finished(self) -> bool:
        return self.state in FINISHED_STATES

    def body(self) -> dict[str, Any]:
        """The public shape of an operation (Panel responses). Nothing secret is stored, so nothing is hidden."""
        return {
            "id": self.id,
            "worker_id": self.worker_id,
            "kind": self.kind,
            "model": self.model,
            "requested_by": self.requested_by,
            "state": self.state,
            "result_code": self.result_code,
            "bytes_done": self.bytes_done,
            "bytes_total": self.bytes_total,
            "warnings": list(self.warnings),
            "override": self.override,
            "retries": self.retries,
            "started_at": _iso(self.started_at),
            "finished_at": _iso(self.finished_at),
        }


def _iso(value: Optional[datetime]) -> Optional[str]:
    return None if value is None else value.isoformat()


class PushInProgress(Exception):
    """The worker already has an Active_Push. ``operation`` is that push."""

    def __init__(self, operation: ModelOperation) -> None:
        super().__init__("a model push is already active on this worker")
        self.operation = operation


class ModelOperationStore(Protocol):
    async def begin_push(
        self,
        worker_id: str,
        model: str,
        requested_by: str,
        *,
        warnings: Sequence[str] = (),
        override: bool = False,
        now: Optional[datetime] = None,
    ) -> ModelOperation:
        """Insert a push in state ``requested``. Raises ``PushInProgress`` when the worker has an Active_Push."""
        ...

    async def create(
        self,
        worker_id: str,
        kind: str,
        model: str,
        requested_by: str,
        state: str,
        *,
        warnings: Sequence[str] = (),
        override: bool = False,
        result_code: Optional[str] = None,
        now: Optional[datetime] = None,
    ) -> ModelOperation: ...

    async def get(self, operation_id: int) -> Optional[ModelOperation]: ...

    async def save(self, operation: ModelOperation) -> Optional[ModelOperation]:
        """Write the mutable fields. ``None`` (nothing written) when the stored row is already finished."""
        ...

    async def active_push(self, worker_id: str) -> Optional[ModelOperation]: ...

    async def active_pushes(self) -> list[ModelOperation]: ...

    async def pending_removals(self, worker_id: Optional[str] = None) -> list[ModelOperation]: ...

    async def list_for(self, worker_id: str, limit: int = KEEP_FINISHED) -> list[ModelOperation]: ...

    async def trim(self, worker_id: str, keep: int = KEEP_FINISHED) -> int:
        """Delete the finished rows of a worker beyond the latest ``keep``. Returns how many."""
        ...


def _now() -> datetime:
    return datetime.now(timezone.utc)


class MemoryModelOperationStore:
    """In-process store, for tests."""

    def __init__(self) -> None:
        self._rows: dict[int, ModelOperation] = {}
        self._next = 1
        self._lock = asyncio.Lock()

    def _insert(self, **fields: Any) -> ModelOperation:
        row = ModelOperation(id=self._next, **fields)
        self._rows[row.id] = row
        self._next += 1
        return row

    async def begin_push(
        self,
        worker_id: str,
        model: str,
        requested_by: str,
        *,
        warnings: Sequence[str] = (),
        override: bool = False,
        now: Optional[datetime] = None,
    ) -> ModelOperation:
        async with self._lock:
            active = await self.active_push(worker_id)
            if active is not None:
                raise PushInProgress(active)
            return self._insert(
                worker_id=worker_id, kind=KIND_PUSH, model=model, requested_by=requested_by, state="requested",
                started_at=now or _now(), warnings=tuple(warnings), override=override,
            )  # fmt: skip

    async def create(
        self,
        worker_id: str,
        kind: str,
        model: str,
        requested_by: str,
        state: str,
        *,
        warnings: Sequence[str] = (),
        override: bool = False,
        result_code: Optional[str] = None,
        now: Optional[datetime] = None,
    ) -> ModelOperation:
        at = now or _now()
        return self._insert(
            worker_id=worker_id, kind=kind, model=model, requested_by=requested_by, state=state, started_at=at,
            warnings=tuple(warnings), override=override, result_code=result_code,
            finished_at=at if state in FINISHED_STATES else None,
        )  # fmt: skip

    async def get(self, operation_id: int) -> Optional[ModelOperation]:
        return self._rows.get(operation_id)

    async def save(self, operation: ModelOperation) -> Optional[ModelOperation]:
        stored = self._rows.get(operation.id)
        if stored is None or stored.finished:
            return None
        self._rows[operation.id] = operation
        return operation

    async def active_push(self, worker_id: str) -> Optional[ModelOperation]:
        for row in sorted(self._rows.values(), key=lambda r: r.id, reverse=True):
            if row.worker_id == worker_id and row.kind == KIND_PUSH and row.state in ACTIVE_PUSH_STATES:
                return row
        return None

    async def active_pushes(self) -> list[ModelOperation]:
        return [r for r in self._rows.values() if r.kind == KIND_PUSH and r.state in ACTIVE_PUSH_STATES]

    async def pending_removals(self, worker_id: Optional[str] = None) -> list[ModelOperation]:
        return [
            r for r in self._rows.values()
            if r.kind == KIND_REMOVAL and r.state == "requested" and worker_id in (None, r.worker_id)
        ]  # fmt: skip

    async def list_for(self, worker_id: str, limit: int = KEEP_FINISHED) -> list[ModelOperation]:
        rows = [r for r in self._rows.values() if r.worker_id == worker_id]
        return sorted(rows, key=lambda r: (r.started_at, r.id), reverse=True)[:limit]

    async def trim(self, worker_id: str, keep: int = KEEP_FINISHED) -> int:
        finished = sorted(
            (r for r in self._rows.values() if r.worker_id == worker_id and r.finished),
            key=lambda r: (r.started_at, r.id),
            reverse=True,
        )
        for row in finished[keep:]:
            del self._rows[row.id]
        return max(0, len(finished) - keep)


_COLUMNS = (
    "id, worker_id, kind, model, requested_by, state, result_code, bytes_done, bytes_total, warnings, override, "
    "retries, started_at, finished_at, progress_at, interrupted_at"
)


class PostgresModelOperationStore:
    """``pleiades.model_operations`` through SQLAlchemy, run in a worker thread."""

    def __init__(self, database_url: str) -> None:
        from sqlalchemy import create_engine  # noqa: PLC0415

        from server.database import sqlalchemy_url  # noqa: PLC0415

        self._engine = create_engine(sqlalchemy_url(database_url), pool_pre_ping=True, pool_size=2, max_overflow=0)

    @staticmethod
    def _row(row: Any) -> ModelOperation:
        warnings = row.warnings if isinstance(row.warnings, list) else json.loads(row.warnings or "[]")
        return ModelOperation(
            id=row.id, worker_id=row.worker_id, kind=row.kind, model=row.model, requested_by=row.requested_by,
            state=row.state, started_at=row.started_at, result_code=row.result_code, bytes_done=row.bytes_done,
            bytes_total=row.bytes_total, warnings=tuple(str(w) for w in warnings), override=row.override,
            retries=row.retries, finished_at=row.finished_at, progress_at=row.progress_at,
            interrupted_at=row.interrupted_at,
        )  # fmt: skip

    async def begin_push(
        self,
        worker_id: str,
        model: str,
        requested_by: str,
        *,
        warnings: Sequence[str] = (),
        override: bool = False,
        now: Optional[datetime] = None,
    ) -> ModelOperation:
        return await asyncio.to_thread(self._begin_push, worker_id, model, requested_by, list(warnings), override, now)

    def _begin_push(
        self, worker_id: str, model: str, requested_by: str, warnings: list[str], override: bool, now: Optional[datetime]
    ) -> ModelOperation:
        from sqlalchemy import text  # noqa: PLC0415

        with self._engine.begin() as conn:
            # The lock on the worker row serializes two pushes for the same worker.
            conn.execute(text('SELECT 1 FROM "pleiades"."workers" WHERE id = :w FOR UPDATE'), {"w": worker_id})
            active = conn.execute(
                text(
                    f'SELECT {_COLUMNS} FROM "pleiades"."model_operations" WHERE worker_id = :w AND kind = \'push\' '
                    "AND state IN ('requested', 'downloading', 'interrupted') ORDER BY id DESC LIMIT 1"
                ),
                {"w": worker_id},
            ).first()
            if active is not None:
                raise PushInProgress(self._row(active))
            row = conn.execute(
                text(
                    'INSERT INTO "pleiades"."model_operations" '
                    "(worker_id, kind, model, requested_by, state, warnings, override, started_at) "
                    "VALUES (:w, 'push', :m, :by, 'requested', CAST(:warnings AS jsonb), :override, COALESCE(:now, now())) "
                    f"RETURNING {_COLUMNS}"
                ),
                {"w": worker_id, "m": model, "by": requested_by, "warnings": json.dumps(warnings), "override": override, "now": now},
            ).one()
            return self._row(row)

    async def create(
        self,
        worker_id: str,
        kind: str,
        model: str,
        requested_by: str,
        state: str,
        *,
        warnings: Sequence[str] = (),
        override: bool = False,
        result_code: Optional[str] = None,
        now: Optional[datetime] = None,
    ) -> ModelOperation:
        return await asyncio.to_thread(
            self._create, worker_id, kind, model, requested_by, state, list(warnings), override, result_code, now
        )

    def _create(
        self, worker_id: str, kind: str, model: str, requested_by: str, state: str, warnings: list[str],
        override: bool, result_code: Optional[str], now: Optional[datetime],
    ) -> ModelOperation:  # fmt: skip
        from sqlalchemy import text  # noqa: PLC0415

        finished = state in FINISHED_STATES
        with self._engine.begin() as conn:
            row = conn.execute(
                text(
                    'INSERT INTO "pleiades"."model_operations" '
                    "(worker_id, kind, model, requested_by, state, warnings, override, result_code, started_at, finished_at) "
                    "VALUES (:w, :kind, :m, :by, :state, CAST(:warnings AS jsonb), :override, :code, "
                    "COALESCE(:now, now()), CASE WHEN :finished THEN COALESCE(:now, now()) END) "
                    f"RETURNING {_COLUMNS}"
                ),
                {
                    "w": worker_id, "kind": kind, "m": model, "by": requested_by, "state": state,
                    "warnings": json.dumps(warnings), "override": override, "code": result_code, "now": now,
                    "finished": finished,
                },
            ).one()  # fmt: skip
            return self._row(row)

    async def get(self, operation_id: int) -> Optional[ModelOperation]:
        return await asyncio.to_thread(self._get, operation_id)

    def _get(self, operation_id: int) -> Optional[ModelOperation]:
        from sqlalchemy import text  # noqa: PLC0415

        with self._engine.connect() as conn:
            row = conn.execute(
                text(f'SELECT {_COLUMNS} FROM "pleiades"."model_operations" WHERE id = :id'), {"id": operation_id}
            ).first()
        return None if row is None else self._row(row)

    async def save(self, operation: ModelOperation) -> Optional[ModelOperation]:
        return await asyncio.to_thread(self._save, operation)

    def _save(self, operation: ModelOperation) -> Optional[ModelOperation]:
        from sqlalchemy import text  # noqa: PLC0415

        with self._engine.begin() as conn:
            row = conn.execute(
                text(
                    'UPDATE "pleiades"."model_operations" SET state = :state, result_code = :code, bytes_done = :done, '
                    "bytes_total = :total, retries = :retries, finished_at = :finished, progress_at = :progress, "
                    "interrupted_at = :interrupted "
                    "WHERE id = :id AND state NOT IN ('preflight_refused', 'completed', 'failed', 'cancelled') "
                    f"RETURNING {_COLUMNS}"
                ),
                {
                    "id": operation.id, "state": operation.state, "code": operation.result_code,
                    "done": operation.bytes_done, "total": operation.bytes_total, "retries": operation.retries,
                    "finished": operation.finished_at, "progress": operation.progress_at,
                    "interrupted": operation.interrupted_at,
                },
            ).first()  # fmt: skip
        return None if row is None else self._row(row)

    async def active_push(self, worker_id: str) -> Optional[ModelOperation]:
        return await asyncio.to_thread(self._one, worker_id)

    def _one(self, worker_id: str) -> Optional[ModelOperation]:
        from sqlalchemy import text  # noqa: PLC0415

        with self._engine.connect() as conn:
            row = conn.execute(
                text(
                    f'SELECT {_COLUMNS} FROM "pleiades"."model_operations" WHERE worker_id = :w AND kind = \'push\' '
                    "AND state IN ('requested', 'downloading', 'interrupted') ORDER BY id DESC LIMIT 1"
                ),
                {"w": worker_id},
            ).first()
        return None if row is None else self._row(row)

    async def active_pushes(self) -> list[ModelOperation]:
        return await asyncio.to_thread(
            self._many,
            "kind = 'push' AND state IN ('requested', 'downloading', 'interrupted')",
            {},
        )

    async def pending_removals(self, worker_id: Optional[str] = None) -> list[ModelOperation]:
        where = "kind = 'removal' AND state = 'requested'"
        params: dict[str, Any] = {}
        if worker_id is not None:
            where += " AND worker_id = :w"
            params["w"] = worker_id
        return await asyncio.to_thread(self._many, where, params)

    def _many(self, where: str, params: dict[str, Any], limit: Optional[int] = None) -> list[ModelOperation]:
        from sqlalchemy import text  # noqa: PLC0415

        suffix = f" LIMIT {int(limit)}" if limit is not None else ""
        with self._engine.connect() as conn:
            rows = conn.execute(
                text(f'SELECT {_COLUMNS} FROM "pleiades"."model_operations" WHERE {where} ORDER BY started_at DESC, id DESC{suffix}'),
                params,
            ).all()
        return [self._row(r) for r in rows]

    async def list_for(self, worker_id: str, limit: int = KEEP_FINISHED) -> list[ModelOperation]:
        return await asyncio.to_thread(self._many, "worker_id = :w", {"w": worker_id}, max(1, int(limit)))

    async def trim(self, worker_id: str, keep: int = KEEP_FINISHED) -> int:
        return await asyncio.to_thread(self._trim, worker_id, keep)

    def _trim(self, worker_id: str, keep: int) -> int:
        from sqlalchemy import text  # noqa: PLC0415

        with self._engine.begin() as conn:
            result = conn.execute(
                text(
                    'DELETE FROM "pleiades"."model_operations" WHERE id IN ('
                    'SELECT id FROM "pleiades"."model_operations" '
                    "WHERE worker_id = :w AND state IN ('preflight_refused', 'completed', 'failed', 'cancelled') "
                    "ORDER BY started_at DESC, id DESC OFFSET :keep)"
                ),
                {"w": worker_id, "keep": max(0, int(keep))},
            )
            return result.rowcount


__all__ = [
    "ACTIVE_PUSH_STATES",
    "FINISHED_STATES",
    "KEEP_FINISHED",
    "KIND_PUSH",
    "KIND_REMOVAL",
    "MemoryModelOperationStore",
    "ModelOperation",
    "ModelOperationStore",
    "PostgresModelOperationStore",
    "PushInProgress",
]
