"""Pure decisions for the Owner-use rule (spec worker-ollama-runtime-tuning, Requirements 9 to 12).
The Owner may load any model in Ollama by hand. The agent leaves such a Foreign_Model alone, reports capacity 0, and
takes the GPU back only after the Owner has been idle for ``OWNER_IDLE_SECONDS``. Nothing here calls Ollama, the GPU
or the clock: the agent gathers the observation and the time and applies the result.
"""
from __future__ import annotations
from dataclasses import dataclass, field
from enum import Enum
from typing import Collection, Mapping, NamedTuple, Sequence

# All four are constants of the code, not settings (Requirements 10.7 and 11.15).
OWNER_IDLE_SECONDS = 600
MIN_SWAP_INTERVAL_SECONDS = 300
GPU_ACTIVE_PERCENT = 5
POLL_SECONDS = 5


class LoadedInfo(NamedTuple):
    """One entry of ``GET /api/ps``."""
    size_gb: float
    size_vram_gb: float
    expires_at: str


@dataclass(frozen=True)
class Observation:
    """What one poll saw. ``None`` means the source could not be read."""
    loaded: Mapping[str, LoadedInfo] | None
    gpu_utilization: tuple[float, ...] | None
    pleiades_busy: bool  # a Pleiades job runs, or a Pleiades load or unload is in progress


@dataclass(frozen=True)
class ActivityState:
    last_activity: float  # monotonic seconds
    last_foreign: frozenset[str] = frozenset()
    last_expires: Mapping[str, str] = field(default_factory=dict)
    restore_set: tuple[str, ...] = ()  # allocated models resident before the first foreign model appeared


class Action(Enum):
    KEEP = "keep"
    WAIT = "wait"
    UNLOAD_AND_RESTORE = "unload_and_restore"


@dataclass(frozen=True)
class SwapDecision:
    action: Action
    unload: tuple[str, ...] = ()
    restore: tuple[str, ...] = ()


def foreign_models(loaded: Collection[str], allocated: Collection[str]) -> tuple[str, ...]:
    """Loaded models that are not in the Allocation, sorted by name."""
    alloc = set(allocated)
    return tuple(sorted({m for m in loaded if m not in alloc}))


def update_activity(prev: ActivityState, obs: Observation, allocated: Collection[str], now: float) -> ActivityState:
    """Fold one poll into the activity state. ``last_activity`` never moves back.

    Signs of Owner activity: a foreign model that was not there at the previous poll, a foreign ``expires_at`` that
    changed, GPU utilization at or above ``GPU_ACTIVE_PERCENT`` while Pleiades is not busy, and an unreadable poll
    while a foreign model was loaded (an unreadable state can only delay a swap, never cause one).
    """
    active = False
    unreadable = obs.loaded is None or obs.gpu_utilization is None
    if unreadable and prev.last_foreign:
        active = True
    if obs.gpu_utilization is not None and not obs.pleiades_busy:
        if any(u >= GPU_ACTIVE_PERCENT for u in obs.gpu_utilization):
            active = True
    if obs.loaded is None:
        last_foreign, last_expires, restore = prev.last_foreign, prev.last_expires, prev.restore_set
    else:
        foreign = foreign_models(obs.loaded, allocated)
        last_foreign = frozenset(foreign)
        last_expires = {m: obs.loaded[m].expires_at for m in foreign}
        if last_foreign - prev.last_foreign:
            active = True
        if any(m in prev.last_expires and prev.last_expires[m] != e for m, e in last_expires.items()):
            active = True
        if foreign:
            restore = prev.restore_set
        else:
            alloc = set(allocated)
            restore = tuple(sorted(m for m in obs.loaded if m in alloc))
    last_activity = max(prev.last_activity, now) if active else prev.last_activity
    return ActivityState(last_activity, last_foreign, last_expires, restore)


def decide_swap(
    loaded: Collection[str], allocated: Collection[str], busy: Collection[str],
    restore_set: Sequence[str], last_activity: float, now: float, idle_limit: float,
    last_swap: float | None, min_interval: float, paused: bool,
) -> SwapDecision:
    """Answer ``KEEP``, ``WAIT`` or ``UNLOAD_AND_RESTORE``, checked in this order (Requirement 11)."""
    if paused:
        return SwapDecision(Action.KEEP)
    foreign = foreign_models(loaded, allocated)
    if not foreign:
        return SwapDecision(Action.KEEP)
    if now < last_activity or now - last_activity < idle_limit:
        return SwapDecision(Action.WAIT)
    alloc = set(allocated)
    if any(m in alloc for m in busy):
        return SwapDecision(Action.WAIT)
    if last_swap is not None and now - last_swap < min_interval:
        return SwapDecision(Action.WAIT)
    restore = tuple(m for m in restore_set if m in alloc)
    return SwapDecision(Action.UNLOAD_AND_RESTORE, unload=foreign, restore=restore)


def ready_capacity(paused: bool, owner_use: bool, swapping: bool, free_slots: int, running_jobs: int) -> int:
    """The ``capacity`` of the ``ready`` message: 0 while a Pause, Owner_Use or a Swap holds."""
    if paused or owner_use or swapping:
        return 0
    return max(0, free_slots - running_jobs)
