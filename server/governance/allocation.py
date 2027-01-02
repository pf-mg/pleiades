"""Model allocation per worker: VRAM validation and the workers fit for a profile.

* ``check_allocation`` (in ``fit.py``) decides whether a list of models fits in one worker: each
  Ollama model alone, and the vLLM models plus the largest Ollama model together, against the
  *usable* VRAM of the worker.
* ``fit_workers`` lists the workers whose *free* VRAM can hold one profile.
* ``AllocationService.set_allocation`` runs the check before it writes (design, section
  "Alocação"). A refused allocation reports the required and the available VRAM. An allocation by an Admin is active at once
  on every worker, also on one with an owner, and it discards any row that still waits for the owner
  (``pending_owner``); ``accept`` only moves such leftover rows to ``active``.

Choices where the specification is silent:

* Usable VRAM is the sum of ``vram_total_gb`` of the GPUs, minus ``reserve_gb`` per GPU. The
  allocation replaces what the worker serves now, so what is loaded today does not count
  against it. Free VRAM (``vram_free_gb``) is what a worker can take right now, and it is what
  the fit list uses.
* The GPUs of a worker are one pool. A model may span several GPUs (vLLM tensor parallelism).
* ``vram_gb`` of a profile is a number per runtime, or a mapping from quantization to number.
  A model with no profile, or with no VRAM figure for its runtime, cannot be validated. It
  makes the allocation refused and is listed in ``unknown``.
* ``worker_allocations.runtime`` holds the runtime the Admin chose for a model. Empty means the Worker
  decides by its own preference (llama.cpp, then Ollama, then vLLM). The fit check uses the chosen
  runtime, or the preferred one among the runtimes the worker reported.

The module does not import the gateway, so it can be tested alone.
"""

from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import dataclass
from typing import Any, Awaitable, Callable, Iterable, Mapping, Optional, Protocol, Sequence

from server.audit import AuditEvent, AuditSink, log_sink
from server.governance.catalog import CatalogService, ModelProfile, ModelState
from server.governance.fit import AllocationCheck, AllocationItem, check_allocation, required_vram_gb
from server.governance.llamacpp_options import wire_settings

__all__ = ["AllocationCheck", "AllocationItem", "check_allocation", "required_vram_gb"]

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


class AllocationNotAllowed(AllocationError):
    """The policy refuses the allocation. ``result.refusals`` says why."""

    def __init__(self, result: "PolicyResult") -> None:
        super().__init__("allocation not allowed: " + ", ".join(r.code for r in result.refusals))
        self.result = result


@dataclass(frozen=True)
class Gpu:
    name: str
    vram_total_gb: float
    vram_free_gb: float


@dataclass(frozen=True)
class WorkerHardware:
    worker_id: str
    gpus: tuple[Gpu, ...] = ()
    # The User_Id of the owner of a Personal_Worker; ``None`` for a worker without an owner.
    owner_user_id: Optional[str] = None

    @property
    def total_gb(self) -> float:
        return sum(g.vram_total_gb for g in self.gpus)

    @property
    def free_gb(self) -> float:
        return sum(g.vram_free_gb for g in self.gpus)

    def usable_gb(self, reserve_gb: float = 0.0) -> float:
        return sum(max(0.0, g.vram_total_gb - reserve_gb) for g in self.gpus)


ADMIN = "admin"
OWNER = "owner"

# Reasons of a refusal in ``PolicyResult``.
ACTOR_NOT_ALLOWED = "actor_not_allowed"
NOT_AVAILABLE = "not_available"
MODEL_BLOCKED = "model_blocked"


@dataclass(frozen=True)
class PolicyRefusal:
    """Why an allocation is refused. ``model`` is empty when the actor is the problem."""

    code: str
    model: str = ""
    state: Optional[str] = None
    reason: str = ""


@dataclass(frozen=True)
class PolicyResult:
    """``allowed`` is false when ``refusals`` is not empty. ``requests`` are the models that
    become Model_Requests (unknown or ``pending_approval``, only for an Owner)."""

    refusals: tuple[PolicyRefusal, ...] = ()
    requests: tuple[str, ...] = ()

    @property
    def allowed(self) -> bool:
        return not self.refusals


def allocation_policy(
    actor_kind: str,
    personal: bool,
    models: Iterable[str],
    states: Mapping[str, Any],
    reasons: Optional[Mapping[str, str]] = None,
) -> PolicyResult:
    """Pure rule of who may allocate which Catalog states to which kind of worker.

    ``states`` maps a model to its Catalog state (a ``ModelState`` or its string); a model that is
    missing, or maps to ``None``, is unknown to the Catalog. ``personal`` says the worker has an
    Owner, and for ``actor_kind == "owner"`` it means the actor is that Owner.

    * Admin, on any worker: every model must be ``available`` (2.1, 2.2). An Admin_Allocation on a worker
      with an Owner is active at once, with no Owner acceptance (worker-model-push-and-panel 6.7, 6.10).
    * Personal worker, Owner: ``available`` and ``local_only`` pass; unknown and
      ``pending_approval`` models are returned as Model_Requests; ``blocked`` and ``unavailable``
      refuse the whole allocation with the model and its reason (3.2, 4.1, 4.5).
    * Any other actor, or an Owner on a worker that is not theirs, is refused (3.7).
    """
    names = sorted({m for m in models})
    reasons = reasons or {}

    def state_of(model: str) -> Optional[str]:
        raw = states.get(model)
        return None if raw is None else str(getattr(raw, "value", raw))

    if actor_kind == ADMIN:
        bad = tuple(
            PolicyRefusal(NOT_AVAILABLE, m, state_of(m), reasons.get(m, ""))
            for m in names
            if state_of(m) != ModelState.AVAILABLE.value
        )
        return PolicyResult(refusals=bad)
    if actor_kind == OWNER and personal:
        blocked = tuple(
            PolicyRefusal(MODEL_BLOCKED, m, state_of(m), reasons.get(m, ""))
            for m in names
            if state_of(m) in (ModelState.BLOCKED.value, ModelState.UNAVAILABLE.value)
        )
        if blocked:
            return PolicyResult(refusals=blocked)
        requests = tuple(m for m in names if state_of(m) in (None, ModelState.PENDING_APPROVAL.value))
        return PolicyResult(requests=requests)
    return PolicyResult(refusals=(PolicyRefusal(ACTOR_NOT_ALLOWED),))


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


def parse_hardware(worker_id: str, hardware: Any, owner_user_id: Optional[str] = None) -> WorkerHardware:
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
    return WorkerHardware(worker_id, tuple(gpus), (owner_user_id or None))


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
                text("SELECT id::text AS id, hardware, owner_user_id::text AS owner_user_id FROM pleiades.workers WHERE state <> 'revoked'")
            ).all()
        return [parse_hardware(row.id, row.hardware, row.owner_user_id) for row in rows]


# --- allocation storage ------------------------------------------------------------------


@dataclass(frozen=True)
class Allocation:
    worker_id: str
    model: str
    requested_by: str
    state: str = ACTIVE
    runtime: str = ""  # empty: the Worker picks by its preference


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
                    'SELECT worker_id, model, requested_by, state, runtime FROM "pleiades"."worker_allocations" '
                    "WHERE worker_id = :w ORDER BY model"
                ),
                {"w": worker_id},
            )
            return [Allocation(r.worker_id, r.model, r.requested_by, r.state, r.runtime or "") for r in rows]

    async def replace(self, worker_id: str, allocations: Sequence[Allocation]) -> None:
        await asyncio.to_thread(self._replace, worker_id, list(allocations))

    def _replace(self, worker_id: str, allocations: list[Allocation]) -> None:
        from sqlalchemy import text  # noqa: PLC0415

        with self._engine.begin() as conn:
            conn.execute(text('DELETE FROM "pleiades"."worker_allocations" WHERE worker_id = :w'), {"w": worker_id})
            for a in allocations:
                conn.execute(
                    text(
                        'INSERT INTO "pleiades"."worker_allocations" (worker_id, model, requested_by, state, runtime) '
                        "VALUES (:w, :m, :by, :state, :rt)"
                    ),
                    {"w": worker_id, "m": a.model, "by": a.requested_by, "state": a.state, "rt": a.runtime or None},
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
        artifacts: Any = None,
    ) -> None:
        self._artifacts = artifacts  # ``ArtifactStore``: the approved Hugging Face revision, hash and size per GGUF model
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
        items: list[dict[str, Any]] = []
        for a in rows:
            item: dict[str, Any] = {
                "model": a.model,
                "vllm_args": dict(profiles[a.model].vllm_args) if a.model in profiles else {},
                **({"runtime": a.runtime} if a.runtime else {}),  # absent: the Worker picks by preference
            }
            profile = profiles.get(a.model)
            if profile is not None and a.runtime in ("", "llamacpp"):  # a llama.cpp target: the build and defaults of the profile
                item.update(wire_settings(profile.llamacpp_build, profile.llamacpp_options))
            artifact = await self._artifact_of(a.model)
            if artifact is not None:
                item["artifact"] = artifact  # revision, file, SHA-256 and size resolved by the Gateway, never by a Worker
            items.append(item)
        return {"managed": True, "models": items}

    async def _artifact_of(self, model: str) -> Optional[dict[str, Any]]:
        if self._artifacts is None or not model.lower().startswith(("hf.co/", "huggingface.co/")):
            return None
        try:
            found = await self._artifacts.get(model)
        except Exception:  # noqa: BLE001 - the allocation still goes out; the worker reports artifact_required
            logger.exception("artifact of %s could not be read", model)
            return None
        return None if found is None else found.to_wire()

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

    async def policy(self, worker: WorkerHardware, models: Iterable[str], actor_kind: str) -> PolicyResult:
        """``allocation_policy`` with the Catalog states and reasons. Its ``requests`` are the Model_Requests."""
        entries = {e.model: e for e in await self._catalog.list_models()}
        states = {m: entries[m].state for m in models if m in entries}
        reasons = {m: entries[m].reason or "" for m in models if m in entries}
        return allocation_policy(actor_kind, bool(worker.owner_user_id), models, states, reasons)

    async def check(self, worker_id: str, items: Iterable[AllocationItem]) -> AllocationCheck:
        worker = await self._worker(worker_id)
        return check_allocation(items, await self._profiles(), worker, reserve_gb=self._reserve_gb)

    async def set_allocation(
        self,
        worker_id: str,
        items: Sequence[AllocationItem],
        *,
        actor: str,
        actor_kind: str,
        origin_ip: str = "",
        runtimes: Optional[Mapping[str, str]] = None,
    ) -> list[Allocation]:
        """Apply the policy, check the fit and store the allocation of a worker.

        ``actor_kind`` is ``"admin"`` or ``"owner"``. Raises ``UnknownWorker``, ``AllocationNotAllowed``
        (policy) or ``AllocationRefused`` (does not fit). The new rows are ``active`` at once for both
        actors. An Admin_Allocation on a worker with an Owner also discards every row that waited for the
        Owner (``pending_owner``), and the audit event names the Owner and the discarded models.
        ``runtimes`` maps a model to the runtime the Admin chose; a model without an entry keeps the Worker's preference.
        """
        from server.workers.model_push import pending_models, replace_allocation  # noqa: PLC0415

        worker = await self._worker(worker_id)
        models = sorted({item.model for item in items})
        policy = await self.policy(worker, models, actor_kind)
        if not policy.allowed:
            raise AllocationNotAllowed(policy)
        result = check_allocation(items, await self._profiles(), worker, reserve_gb=self._reserve_gb)
        if not result.fits:
            raise AllocationRefused(result)
        before = await self._store.list_for(worker_id)
        rows = list(replace_allocation(before, models, actor_kind, worker_id=worker_id, requested_by=actor, runtimes=runtimes))
        await self._store.replace(worker_id, rows)
        details: dict[str, Any] = {"models": len(rows), "state": ACTIVE, "actor_kind": actor_kind}
        if actor_kind == ADMIN and worker.owner_user_id:
            details["owner_user_id"] = worker.owner_user_id
            details["model_names"] = models
            details["discarded_pending"] = list(pending_models(before))
        await self._audit(AuditEvent(actor, "worker_allocation.set", worker_id, origin_ip, details=details))
        await self._notify(worker_id)
        return rows

    async def list_for(self, worker_id: str) -> list[Allocation]:
        return await self._store.list_for(worker_id)

    async def pending(self, worker_id: str) -> list[Allocation]:
        """Rows of a personal worker that wait for the owner to accept them."""
        return [a for a in await self._store.list_for(worker_id) if a.state == PENDING_OWNER]

    async def accept(self, worker_id: str, *, actor: str, origin_ip: str = "") -> list[Allocation]:
        """The owner accepts the allocation an administrator requested.

        Every ``pending_owner`` row becomes ``active`` and the worker receives the new allocation. The fit
        was checked when the administrator set it, so it is not checked again. Returns the accepted rows
        (empty when nothing was waiting, and then nothing is written).
        """
        from server.workers.model_push import accept_pending  # noqa: PLC0415

        rows = await self._store.list_for(worker_id)
        waiting = [a for a in rows if a.state == PENDING_OWNER]
        if not waiting:
            return []
        after = accept_pending(rows)
        accepted = [a for a in after if a.model in {w.model for w in waiting}]
        await self._store.replace(worker_id, list(after))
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
