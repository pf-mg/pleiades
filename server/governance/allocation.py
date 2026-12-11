"""Model allocation per worker: VRAM validation and the workers fit for a profile.

* ``check_allocation`` decides whether a list of models fits in one worker. The required VRAM
  is the sum, over the models, of the profile VRAM for the runtime that serves each model
  (Requirements 25.1 and 25.4). The sum is compared with the *usable* VRAM of the worker.
* ``fit_workers`` lists the workers whose *free* VRAM can hold one profile (Requirement 23.4).
* ``AllocationService.set_allocation`` runs the check before it writes (design, section
  "Alocação"). A refused allocation reports the required and the available VRAM. In a personal
  worker (one with an owner) an allocation requested by someone else is stored as
  ``pending_owner`` until the owner accepts it (Requirement 25.5).

Choices where the specification is silent:

* Usable VRAM is the sum of ``vram_total_gb`` of the GPUs, minus ``reserve_gb`` per GPU. The
  allocation replaces what the worker serves now, so what is loaded today does not count
  against it. Free VRAM (``vram_free_gb``) is what a worker can take right now, and it is what
  the fit list uses.
* The GPUs of a worker are one pool. A model may span several GPUs (vLLM tensor parallelism).
* ``vram_gb`` of a profile is a number per runtime, or a mapping from quantization to number.
  A model with no profile, or with no VRAM figure for its runtime, cannot be validated. It
  makes the allocation refused and is listed in ``unknown``.
* The table ``worker_allocations`` has no runtime column. The runtime is used for the check
  only and is not stored.

The module does not import the gateway, so it can be tested alone.
"""

from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import dataclass, field
from typing import Any, Awaitable, Callable, Iterable, Mapping, Optional, Protocol, Sequence

from server.audit import AuditEvent, AuditSink, log_sink
from server.governance.catalog import CatalogService, ModelProfile

logger = logging.getLogger(__name__)

ACTIVE = "active"
PENDING_OWNER = "pending_owner"


class AllocationError(Exception):
    """Base class of the allocation errors."""


class UnknownWorker(AllocationError):
    """The worker is not known."""


class AllocationRefused(AllocationError):
    """The allocation does not fit. ``check`` holds the required and the available VRAM."""

    def __init__(self, check: "AllocationCheck") -> None:
        super().__init__(
            f"allocation refused: {check.required_gb:g} GB required, {check.available_gb:g} GB available"
        )
        self.check = check


@dataclass(frozen=True)
class Gpu:
    name: str
    vram_total_gb: float
    vram_free_gb: float


@dataclass(frozen=True)
class WorkerHardware:
    worker_id: str
    gpus: tuple[Gpu, ...] = ()
    owner_email: Optional[str] = None

    @property
    def total_gb(self) -> float:
        return sum(g.vram_total_gb for g in self.gpus)

    @property
    def free_gb(self) -> float:
        return sum(g.vram_free_gb for g in self.gpus)

    def usable_gb(self, reserve_gb: float = 0.0) -> float:
        return sum(max(0.0, g.vram_total_gb - reserve_gb) for g in self.gpus)


@dataclass(frozen=True)
class AllocationItem:
    model: str
    runtime: str


@dataclass(frozen=True)
class AllocationCheck:
    fits: bool
    required_gb: float
    available_gb: float
    # Models without a profile or without a VRAM figure for their runtime.
    unknown: tuple[str, ...] = field(default_factory=tuple)


def required_vram_gb(profile: Optional[ModelProfile], runtime: str) -> Optional[float]:
    """VRAM the profile needs on ``runtime``, or ``None`` when the profile has no figure."""
    if profile is None:
        return None
    value: Any = profile.vram_gb.get(runtime)
    if isinstance(value, Mapping):
        value = value.get(profile.quantization or "")
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0:
        return None
    return float(value)


def check_allocation(
    items: Iterable[AllocationItem],
    profiles: Mapping[str, ModelProfile],
    hardware: WorkerHardware,
    *,
    reserve_gb: float = 0.0,
) -> AllocationCheck:
    """Accept when the VRAM of all models, each on its runtime, fits the usable VRAM."""
    required = 0.0
    unknown: list[str] = []
    seen: set[tuple[str, str]] = set()
    for item in items:
        key = (item.model, item.runtime)
        if key in seen:
            continue
        seen.add(key)
        need = required_vram_gb(profiles.get(item.model), item.runtime)
        if need is None:
            unknown.append(item.model)
        else:
            required += need
    available = hardware.usable_gb(reserve_gb)
    return AllocationCheck(
        fits=not unknown and required <= available,
        required_gb=required,
        available_gb=available,
        unknown=tuple(unknown),
    )


def fit_workers(profile: ModelProfile, runtime: str, workers: Iterable[WorkerHardware]) -> list[str]:
    """Ids of the workers whose free VRAM holds the profile on ``runtime``, sorted."""
    need = required_vram_gb(profile, runtime)
    if need is None:
        return []
    return sorted(w.worker_id for w in workers if need <= w.free_gb)


# --- worker hardware ---------------------------------------------------------------------


class HardwareDirectory(Protocol):
    async def hardware(self) -> list[WorkerHardware]: ...


class MemoryHardwareDirectory:
    """In-process directory, for tests and for a gateway without a worker table."""

    def __init__(self, workers: Iterable[WorkerHardware] = ()) -> None:
        self._workers = list(workers)

    def set_workers(self, workers: Iterable[WorkerHardware]) -> None:
        self._workers = list(workers)

    async def hardware(self) -> list[WorkerHardware]:
        return list(self._workers)


def parse_hardware(worker_id: str, hardware: Any, owner_email: Optional[str] = None) -> WorkerHardware:
    """Build a ``WorkerHardware`` from the heartbeat JSON ``{"gpus": [{name, vram_total_gb, vram_free_gb}]}``."""
    if isinstance(hardware, (str, bytes)):
        hardware = json.loads(hardware or "{}")
    gpus: list[Gpu] = []
    for raw in (hardware or {}).get("gpus") or []:
        if not isinstance(raw, Mapping):
            continue
        try:
            total = float(raw.get("vram_total_gb") or 0)
            free = float(raw.get("vram_free_gb") if raw.get("vram_free_gb") is not None else total)
        except (TypeError, ValueError):
            continue
        gpus.append(Gpu(str(raw.get("name") or ""), max(0.0, total), max(0.0, min(free, total))))
    return WorkerHardware(worker_id, tuple(gpus), (owner_email or None))


class PostgresHardwareDirectory:
    """Reads the hardware of ``pleiades.workers``. It is empty until that table exists."""

    def __init__(self, database_url: str) -> None:
        from sqlalchemy import create_engine  # noqa: PLC0415

        from server.database import sqlalchemy_url  # noqa: PLC0415

        self._engine = create_engine(sqlalchemy_url(database_url), pool_pre_ping=True, pool_size=1, max_overflow=0)

    async def hardware(self) -> list[WorkerHardware]:
        return await asyncio.to_thread(self._hardware)

    def _hardware(self) -> list[WorkerHardware]:
        from sqlalchemy import text  # noqa: PLC0415

        with self._engine.connect() as conn:
            if conn.execute(text("SELECT to_regclass('pleiades.workers')")).scalar() is None:
                return []
            rows = conn.execute(
                text("SELECT id::text AS id, hardware, owner_email FROM pleiades.workers WHERE state <> 'revoked'")
            ).all()
        return [parse_hardware(row.id, row.hardware, row.owner_email) for row in rows]


# --- allocation storage ------------------------------------------------------------------


@dataclass(frozen=True)
class Allocation:
    worker_id: str
    model: str
    requested_by: str
    state: str = ACTIVE


class AllocationStore(Protocol):
    async def list_for(self, worker_id: str) -> list[Allocation]: ...
    async def replace(self, worker_id: str, allocations: Sequence[Allocation]) -> None: ...


class MemoryAllocationStore:
    def __init__(self) -> None:
        self._rows: dict[str, list[Allocation]] = {}

    async def list_for(self, worker_id: str) -> list[Allocation]:
        return list(self._rows.get(worker_id, []))

    async def replace(self, worker_id: str, allocations: Sequence[Allocation]) -> None:
        self._rows[worker_id] = list(allocations)


class PostgresAllocationStore:
    """``pleiades.worker_allocations``. ``replace`` runs in one transaction."""

    def __init__(self, database_url: str) -> None:
        from sqlalchemy import create_engine  # noqa: PLC0415

        from server.database import sqlalchemy_url  # noqa: PLC0415

        self._engine = create_engine(sqlalchemy_url(database_url), pool_pre_ping=True, pool_size=1, max_overflow=0)

    async def list_for(self, worker_id: str) -> list[Allocation]:
        return await asyncio.to_thread(self._list_for, worker_id)

    def _list_for(self, worker_id: str) -> list[Allocation]:
        from sqlalchemy import text  # noqa: PLC0415

        with self._engine.connect() as conn:
            rows = conn.execute(
                text(
                    'SELECT worker_id, model, requested_by, state FROM "pleiades"."worker_allocations" '
                    "WHERE worker_id = :w ORDER BY model"
                ),
                {"w": worker_id},
            )
            return [Allocation(r.worker_id, r.model, r.requested_by, r.state) for r in rows]

    async def replace(self, worker_id: str, allocations: Sequence[Allocation]) -> None:
        await asyncio.to_thread(self._replace, worker_id, list(allocations))

    def _replace(self, worker_id: str, allocations: list[Allocation]) -> None:
        from sqlalchemy import text  # noqa: PLC0415

        with self._engine.begin() as conn:
            conn.execute(text('DELETE FROM "pleiades"."worker_allocations" WHERE worker_id = :w'), {"w": worker_id})
            for a in allocations:
                conn.execute(
                    text(
                        'INSERT INTO "pleiades"."worker_allocations" (worker_id, model, requested_by, state) '
                        "VALUES (:w, :m, :by, :state)"
                    ),
                    {"w": worker_id, "m": a.model, "by": a.requested_by, "state": a.state},
                )


# --- service -----------------------------------------------------------------------------


class AllocationService:
    def __init__(
        self,
        catalog: CatalogService,
        hardware: HardwareDirectory,
        store: AllocationStore,
        audit: AuditSink = log_sink,
        *,
        reserve_gb: float = 0.0,
    ) -> None:
        self._catalog = catalog
        self._hardware = hardware
        self._store = store
        self._audit = audit
        self._reserve_gb = reserve_gb
        self._listeners: list[Callable[[str], Awaitable[Any]]] = []

    def add_listener(self, listener: Callable[[str], Awaitable[Any]]) -> None:
        """Call ``listener(worker_id)`` after an allocation is stored (the hub sends it to the worker)."""
        self._listeners.append(listener)

    async def worker_body(self, worker_id: str) -> dict[str, Any]:
        """The ``allocation`` message body: the active models and their vLLM arguments.

        A worker with no active allocation is not managed (``managed`` is false) and keeps announcing
        every model its runtime lists. Rows waiting for the owner (``pending_owner``) are not sent.
        """
        rows = [a for a in await self._store.list_for(worker_id) if a.state == ACTIVE]
        if not rows:
            return {"managed": False, "models": []}
        profiles = await self._profiles()
        return {
            "managed": True,
            "models": [
                {"model": a.model, "vllm_args": dict(profiles[a.model].vllm_args) if a.model in profiles else {}}
                for a in rows
            ],
        }

    async def _notify(self, worker_id: str) -> None:
        for listener in self._listeners:
            try:
                await listener(worker_id)
            except Exception:  # noqa: BLE001 - the allocation is stored; the worker gets it on its next connection
                logger.exception("allocation listener failed")

    async def _profiles(self) -> dict[str, ModelProfile]:
        return {p.model: p for p in await self._catalog.list_profiles()}

    async def _worker(self, worker_id: str) -> WorkerHardware:
        for worker in await self._hardware.hardware():
            if worker.worker_id == worker_id:
                return worker
        raise UnknownWorker(worker_id)

    async def check(self, worker_id: str, items: Iterable[AllocationItem]) -> AllocationCheck:
        worker = await self._worker(worker_id)
        return check_allocation(items, await self._profiles(), worker, reserve_gb=self._reserve_gb)

    async def set_allocation(
        self,
        worker_id: str,
        items: Sequence[AllocationItem],
        *,
        actor: str,
        origin_ip: str = "",
    ) -> list[Allocation]:
        """Validate and store the allocation of a worker. Raises ``AllocationRefused`` when it does not fit."""
        worker = await self._worker(worker_id)
        result = check_allocation(items, await self._profiles(), worker, reserve_gb=self._reserve_gb)
        if not result.fits:
            raise AllocationRefused(result)
        personal = bool(worker.owner_email) and (worker.owner_email or "").lower() != (actor or "").lower()
        state = PENDING_OWNER if personal else ACTIVE
        models = sorted({item.model for item in items})
        rows = [Allocation(worker_id, model, actor, state) for model in models]
        await self._store.replace(worker_id, rows)
        await self._audit(
            AuditEvent(actor, "worker_allocation.set", worker_id, origin_ip, details={"models": len(rows), "state": state})
        )
        await self._notify(worker_id)
        return rows

    async def list_for(self, worker_id: str) -> list[Allocation]:
        return await self._store.list_for(worker_id)

    async def pending(self, worker_id: str) -> list[Allocation]:
        """Rows of a personal worker that wait for the owner to accept them."""
        return [a for a in await self._store.list_for(worker_id) if a.state == PENDING_OWNER]

    async def accept(self, worker_id: str, *, actor: str, origin_ip: str = "") -> list[Allocation]:
        """The owner accepts the allocation an administrator requested (Requirement 25.5).

        Every ``pending_owner`` row becomes ``active`` and the worker receives the new allocation. The fit
        was checked when the administrator set it, so it is not checked again. Returns the accepted rows
        (empty when nothing was waiting, and then nothing is written).
        """
        rows = await self._store.list_for(worker_id)
        waiting = [a for a in rows if a.state == PENDING_OWNER]
        if not waiting:
            return []
        accepted = [Allocation(a.worker_id, a.model, a.requested_by, ACTIVE) for a in waiting]
        await self._store.replace(worker_id, [a for a in rows if a.state != PENDING_OWNER] + accepted)
        await self._audit(
            AuditEvent(actor, "worker_allocation.accept", worker_id, origin_ip, details={"models": len(accepted)})
        )
        await self._notify(worker_id)
        return accepted

    async def fit_workers(self, model: str, runtime: str) -> list[str]:
        """Workers with enough free VRAM for the profile of ``model`` on ``runtime``."""
        profile = await self._catalog.get_profile(model)
        if profile is None:
            return []
        return fit_workers(profile, runtime, await self._hardware.hardware())
