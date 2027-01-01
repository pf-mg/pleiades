"""Fit rules: does a model fit in the GPU of a worker (pure functions, no I/O).

* ``fit_status`` gives the Fit_Status of one model on one runtime:
  ``fits`` when the required VRAM is at most the usable VRAM, ``too_large`` when it is more or when
  the worker has no GPU, ``unknown_vram`` when the profile has no figure for the runtime.
* ``check_allocation`` decides whether an allocation fits in a worker.
  Ollama keeps one model loaded at a time and the worker swaps them, so each Ollama model must fit
  alone. Every vLLM model stays loaded, so the vLLM models together plus the largest Ollama model
  must fit. ``required_gb`` of the result is that figure.

The module does not import the allocation module, so ``allocation.py`` can import from here.
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Iterable, Literal, Mapping, Optional, Protocol, Sequence

logger = logging.getLogger(__name__)

FitStatus = Literal["fits", "too_large", "unknown_vram", "offloaded"]

FITS: FitStatus = "fits"
TOO_LARGE: FitStatus = "too_large"
UNKNOWN_VRAM: FitStatus = "unknown_vram"
OFFLOADED: FitStatus = "offloaded"

OLLAMA = "ollama"
NO_GPU_REASON = "no GPU"


class HardwareLike(Protocol):
    """What the fit rules read from a worker (``WorkerHardware`` satisfies it)."""

    @property
    def gpus(self) -> Sequence[Any]: ...

    def usable_gb(self, reserve_gb: float = 0.0) -> float: ...


class ProfileLike(Protocol):
    vram_gb: Mapping[str, Any]
    quantization: Optional[str]


@dataclass(frozen=True)
class FitResult:
    status: FitStatus
    required_gb: Optional[float]
    usable_gb: float
    reason: str


# The Worker serves a model on the first of these that it reports, unless the allocation names a runtime.
RUNTIME_PREFERENCE: tuple[str, ...] = ("llamacpp", "ollama", "vllm")


def preferred_runtime(available: Iterable[str]) -> str:
    """The runtime the Worker prefers among ``available``; llama.cpp when nothing is known."""
    have = set(available)
    return next((r for r in RUNTIME_PREFERENCE if r in have), RUNTIME_PREFERENCE[0])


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


def required_vram_gb(profile: Optional[ProfileLike], runtime: str) -> Optional[float]:
    """VRAM the profile needs on ``runtime``, or ``None`` when the profile has no figure."""
    if profile is None:
        return None
    value: Any = profile.vram_gb.get(runtime)
    if isinstance(value, Mapping):
        value = value.get(profile.quantization or "")
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0:
        return None
    return float(value)


def fit_status(
    profile: Optional[ProfileLike],
    runtime: str,
    hardware: HardwareLike,
    reserve_gb: float = 0.0,
) -> FitResult:
    """Fit_Status of one model on ``runtime`` for the worker ``hardware``."""
    usable = hardware.usable_gb(reserve_gb) if hardware.gpus else 0.0
    required = required_vram_gb(profile, runtime)
    if not hardware.gpus:
        return FitResult(TOO_LARGE, required, 0.0, NO_GPU_REASON)
    if required is None:
        return FitResult(UNKNOWN_VRAM, None, usable, f"no VRAM figure for runtime {runtime}")
    if required <= usable:
        return FitResult(FITS, required, usable, "")
    return FitResult(TOO_LARGE, required, usable, f"requires {required:g} GB, {usable:g} GB usable")


def check_allocation(
    items: Iterable[AllocationItem],
    profiles: Mapping[str, ProfileLike],
    hardware: HardwareLike,
    *,
    reserve_gb: float = 0.0,
) -> AllocationCheck:
    """Accept when each Ollama model fits alone and the vLLM models plus the largest Ollama model fit."""
    other_total = 0.0
    largest_ollama = 0.0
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
        elif item.runtime == OLLAMA:
            largest_ollama = max(largest_ollama, need)
        else:
            other_total += need
    required = other_total + largest_ollama
    available = hardware.usable_gb(reserve_gb)
    return AllocationCheck(
        fits=not unknown and required <= available,
        required_gb=required,
        available_gb=available,
        unknown=tuple(unknown),
    )


# --- fit storage and service -------------------------------------------------------------
#
# ``FitService`` keeps the Fit_Status columns of ``worker_models`` (migration 0010):
#
# * ``refresh`` recomputes the status of every model row of a worker, announced or allocated, so an
#   unmanaged worker is covered too. It never overwrites ``offloaded``.
# * ``mark_offloaded`` and ``clear_offloaded`` set and lift ``offloaded`` (7.7, 7.8). A cleared row goes
#   back to ``unknown_vram`` (not claimable) until the next ``refresh`` checks it again.
# * A transition into ``too_large`` or ``offloaded`` writes one warning line with the worker, the model
#   and the reason, and no request content (8.3).


@dataclass(frozen=True)
class WorkerModelFit:
    """One ``worker_models`` row, with its Fit_Status columns."""

    worker_id: str
    model: str
    runtime: str
    status: FitStatus = UNKNOWN_VRAM
    reason: str = ""
    required_gb: Optional[float] = None
    usable_gb: Optional[float] = None
    residency: Optional[float] = None
    checked_at: Optional[datetime] = None


class FitStore(Protocol):
    async def list_rows(self, worker_id: str) -> list[WorkerModelFit]: ...

    async def save_fit(self, worker_id: str, results: Sequence[WorkerModelFit]) -> None:
        """Write status, reason, required, usable and checked_at of rows that are not ``offloaded``."""

    async def mark_offloaded(
        self, worker_id: str, model: str, residency: Optional[float], reason: str, now: datetime
    ) -> int:
        """Set ``offloaded`` on every runtime row of the model. Returns the rows changed."""

    async def clear_offloaded(self, worker_id: str, models: Optional[Sequence[str]]) -> list[str]:
        """Set ``unknown_vram`` on the ``offloaded`` rows (of ``models``, or all). Returns the models cleared."""

    async def worker_ids(self, model: Optional[str] = None) -> list[str]:
        """Workers with rows (with rows of ``model`` when given)."""


class _ProfileSource(Protocol):
    async def get_profile(self, model: str) -> Optional[ProfileLike]: ...


class _WorkerHardware(HardwareLike, Protocol):
    @property
    def worker_id(self) -> str: ...


class _HardwareSource(Protocol):
    async def hardware(self) -> Sequence[_WorkerHardware]: ...


class MemoryFitStore:
    """In-process store, for tests. ``set_models`` stands in for the hello of a worker."""

    def __init__(self) -> None:
        self._rows: dict[tuple[str, str, str], WorkerModelFit] = {}

    def set_models(self, worker_id: str, models: Iterable[tuple[str, str]]) -> None:
        """Replace the rows of a worker with ``(model, runtime)`` pairs, each ``unknown_vram``."""
        self._rows = {k: v for k, v in self._rows.items() if k[0] != worker_id}
        for model, runtime in models:
            self._rows[(worker_id, model, runtime)] = WorkerModelFit(worker_id, model, runtime)

    async def list_rows(self, worker_id: str) -> list[WorkerModelFit]:
        return sorted((r for k, r in self._rows.items() if k[0] == worker_id), key=lambda r: (r.model, r.runtime))

    async def save_fit(self, worker_id: str, results: Sequence[WorkerModelFit]) -> None:
        for r in results:
            key = (worker_id, r.model, r.runtime)
            current = self._rows.get(key)
            if current is None or current.status == OFFLOADED:
                continue
            self._rows[key] = WorkerModelFit(
                worker_id, r.model, r.runtime, r.status, r.reason, r.required_gb, r.usable_gb,
                current.residency, r.checked_at,
            )  # fmt: skip

    async def mark_offloaded(
        self, worker_id: str, model: str, residency: Optional[float], reason: str, now: datetime
    ) -> int:
        changed = 0
        for key, row in list(self._rows.items()):
            if key[0] == worker_id and key[1] == model:
                self._rows[key] = WorkerModelFit(
                    worker_id, model, row.runtime, OFFLOADED, reason, row.required_gb, row.usable_gb, residency, now
                )
                changed += 1
        return changed

    async def clear_offloaded(self, worker_id: str, models: Optional[Sequence[str]]) -> list[str]:
        wanted = None if models is None else set(models)
        cleared: list[str] = []
        for key, row in list(self._rows.items()):
            if key[0] == worker_id and row.status == OFFLOADED and (wanted is None or key[1] in wanted):
                self._rows[key] = WorkerModelFit(
                    worker_id, row.model, row.runtime, UNKNOWN_VRAM, "", row.required_gb, row.usable_gb, None, None
                )
                cleared.append(row.model)
        return sorted(set(cleared))

    async def worker_ids(self, model: Optional[str] = None) -> list[str]:
        return sorted({k[0] for k in self._rows if model is None or k[1] == model})


class PostgresFitStore:
    """The Fit_Status columns of ``pleiades.worker_models``."""

    def __init__(self, database_url: str) -> None:
        from sqlalchemy import create_engine  # noqa: PLC0415

        from server.database import sqlalchemy_url  # noqa: PLC0415

        self._engine = create_engine(sqlalchemy_url(database_url), pool_pre_ping=True, pool_size=1, max_overflow=0)

    async def list_rows(self, worker_id: str) -> list[WorkerModelFit]:
        return await asyncio.to_thread(self._list_rows, worker_id)

    def _list_rows(self, worker_id: str) -> list[WorkerModelFit]:
        from sqlalchemy import text  # noqa: PLC0415

        with self._engine.connect() as conn:
            rows = conn.execute(
                text(
                    "SELECT worker_id, model, runtime, fit_status, fit_reason, required_vram_gb, usable_vram_gb, "
                    'gpu_residency, fit_checked_at FROM "pleiades"."worker_models" '
                    "WHERE worker_id = :w ORDER BY model, runtime"
                ),
                {"w": worker_id},
            )
            return [
                WorkerModelFit(
                    r.worker_id, r.model, r.runtime, r.fit_status, r.fit_reason or "", r.required_vram_gb,
                    r.usable_vram_gb, r.gpu_residency, r.fit_checked_at,
                )  # fmt: skip
                for r in rows
            ]

    async def save_fit(self, worker_id: str, results: Sequence[WorkerModelFit]) -> None:
        await asyncio.to_thread(self._save_fit, worker_id, list(results))

    def _save_fit(self, worker_id: str, results: list[WorkerModelFit]) -> None:
        from sqlalchemy import text  # noqa: PLC0415

        if not results:
            return
        with self._engine.begin() as conn:
            for r in results:
                conn.execute(
                    text(
                        'UPDATE "pleiades"."worker_models" SET fit_status = :status, fit_reason = :reason, '
                        "required_vram_gb = :req, usable_vram_gb = :use, fit_checked_at = :at "
                        "WHERE worker_id = :w AND model = :m AND runtime = :rt AND fit_status <> 'offloaded'"
                    ),
                    {
                        "status": r.status, "reason": r.reason or None, "req": r.required_gb, "use": r.usable_gb,
                        "at": r.checked_at, "w": worker_id, "m": r.model, "rt": r.runtime,
                    },
                )  # fmt: skip

    async def mark_offloaded(
        self, worker_id: str, model: str, residency: Optional[float], reason: str, now: datetime
    ) -> int:
        return await asyncio.to_thread(self._mark_offloaded, worker_id, model, residency, reason, now)

    def _mark_offloaded(
        self, worker_id: str, model: str, residency: Optional[float], reason: str, now: datetime
    ) -> int:
        from sqlalchemy import text  # noqa: PLC0415

        with self._engine.begin() as conn:
            result = conn.execute(
                text(
                    'UPDATE "pleiades"."worker_models" SET fit_status = \'offloaded\', fit_reason = :reason, '
                    "gpu_residency = :res, fit_checked_at = :at WHERE worker_id = :w AND model = :m"
                ),
                {"reason": reason or None, "res": residency, "at": now, "w": worker_id, "m": model},
            )
            return int(result.rowcount or 0)

    async def clear_offloaded(self, worker_id: str, models: Optional[Sequence[str]]) -> list[str]:
        return await asyncio.to_thread(self._clear_offloaded, worker_id, None if models is None else list(models))

    def _clear_offloaded(self, worker_id: str, models: Optional[list[str]]) -> list[str]:
        from sqlalchemy import text  # noqa: PLC0415

        with self._engine.begin() as conn:
            rows = conn.execute(
                text(
                    'UPDATE "pleiades"."worker_models" SET fit_status = \'unknown_vram\', fit_reason = NULL, '
                    "gpu_residency = NULL, fit_checked_at = NULL "
                    "WHERE worker_id = :w AND fit_status = 'offloaded' AND (:all OR model = ANY(:ms)) "
                    "RETURNING model"
                ),
                {"w": worker_id, "all": models is None, "ms": models or []},
            )
            return sorted({r.model for r in rows})

    async def worker_ids(self, model: Optional[str] = None) -> list[str]:
        return await asyncio.to_thread(self._worker_ids, model)

    def _worker_ids(self, model: Optional[str]) -> list[str]:
        from sqlalchemy import text  # noqa: PLC0415

        with self._engine.connect() as conn:
            rows = conn.execute(
                text(
                    'SELECT DISTINCT worker_id FROM "pleiades"."worker_models" '
                    "WHERE (:any OR model = :m) ORDER BY worker_id"
                ),
                {"any": model is None, "m": model or ""},
            )
            return [r.worker_id for r in rows]


class FitService:
    def __init__(
        self,
        store: FitStore,
        profiles: _ProfileSource,
        hardware: _HardwareSource,
        *,
        reserve_gb: float = 0.0,
    ) -> None:
        self._store = store
        self._profiles = profiles
        self._hardware = hardware
        self._reserve_gb = reserve_gb

    @staticmethod
    def _warn(worker_id: str, model: str, status: str, reason: str) -> None:
        logger.warning("worker %s model %s fit_status=%s reason=%s", worker_id, model, status, reason or "-")

    async def list_for(self, worker_id: str) -> list[WorkerModelFit]:
        return await self._store.list_rows(worker_id)

    async def refresh(self, worker_id: str) -> list[WorkerModelFit]:
        """Recompute the Fit_Status of every model row of the worker, except the ``offloaded`` ones.

        A worker the directory does not know is left as it is. Returns the rows after the update.
        """
        rows = await self._store.list_rows(worker_id)
        if not rows:
            return rows
        worker = next((w for w in await self._hardware.hardware() if w.worker_id == worker_id), None)
        if worker is None:
            return rows
        now = datetime.now(timezone.utc)
        results: list[WorkerModelFit] = []
        profile_cache: dict[str, Optional[ProfileLike]] = {}
        for row in rows:
            if row.status == OFFLOADED:
                continue
            if row.model not in profile_cache:
                profile_cache[row.model] = await self._profiles.get_profile(row.model)
            result = fit_status(profile_cache[row.model], row.runtime, worker, self._reserve_gb)
            results.append(
                WorkerModelFit(
                    worker_id, row.model, row.runtime, result.status, result.reason, result.required_gb,
                    result.usable_gb, row.residency, now,
                )  # fmt: skip
            )
            if result.status == TOO_LARGE and row.status != TOO_LARGE:
                self._warn(worker_id, row.model, result.status, result.reason)
        await self._store.save_fit(worker_id, results)
        return await self._store.list_rows(worker_id)

    async def mark_offloaded(
        self, worker_id: str, model: str, residency: Optional[float] = None, reason: str = ""
    ) -> bool:
        """Set ``offloaded`` on a model of the worker. Returns whether the model has a row."""
        rows = [r for r in await self._store.list_rows(worker_id) if r.model == model]
        if not rows:
            return False
        text = reason or (
            f"GPU residency {residency * 100:.0f}%" if residency is not None else "model spilled into system RAM"
        )
        changed = await self._store.mark_offloaded(worker_id, model, residency, text, datetime.now(timezone.utc))
        if changed and any(r.status != OFFLOADED for r in rows):
            self._warn(worker_id, model, OFFLOADED, text)
        return bool(changed)

    async def clear_offloaded(self, worker_id: str, models: Optional[Iterable[str]] = None) -> list[str]:
        """Lift ``offloaded`` on the models (all when ``None``) so the next ``refresh`` checks them again."""
        return await self._store.clear_offloaded(worker_id, None if models is None else sorted(set(models)))

    async def refresh_all(self) -> None:
        for worker_id in await self._store.worker_ids():
            await self.refresh(worker_id)

    async def on_model_changed(self, model: str) -> None:
        """Catalog listener: a state or profile change clears ``offloaded`` of the model and re-checks its workers."""
        for worker_id in await self._store.worker_ids(model):
            await self.clear_offloaded(worker_id, [model])
            await self.refresh(worker_id)

    async def on_allocation_changed(self, worker_id: str) -> None:
        """Allocation listener: clears every ``offloaded`` of the worker and re-checks it."""
        await self.clear_offloaded(worker_id)
        await self.refresh(worker_id)
