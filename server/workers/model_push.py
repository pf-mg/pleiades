"""Model push: pure rules of the Push_Preflight, the operation state machine and the Allocation replacement.

Every function here is pure (no I/O) so that property-based tests cover it. The orchestration that uses them
(routes, the ``model_operations`` table, the WebSocket messages) is added next to them in later tasks.

* ``parse_model_reference`` and ``is_cloud_reference``: the Reference_Format and the Cloud_Model rule.
* ``fit_status`` and ``disk_verdict``: the GPU and disk checks of a push.
* ``push_preflight_verdict``: the documented order of the checks (format, cloud, Catalog state, disk, fit).
* ``next_operation_state``: the transition table of Requirement 4.
* ``replace_allocation`` and ``accept_pending``: the Admin_Allocation of Requirement 6.

This module imports ``server.governance.allocation`` at the top. That module imports from here only inside
its methods, so there is no import cycle.
"""

from __future__ import annotations

import math
import re
from dataclasses import dataclass, replace
from typing import Iterable, Literal, Optional, Union

from server.governance.allocation import ACTIVE, ADMIN, OWNER, PENDING_OWNER, Allocation
from server.governance.fit import FITS, TOO_LARGE, UNKNOWN_VRAM, FitStatus
from server.workers.model_registry import VramEstimate

# --- model reference ----------------------------------------------------------------------

REFERENCE_MAX_LENGTH = 200
CLOUD_SUFFIXES = (":cloud", "-cloud")

_SEGMENT = r"[a-z0-9][a-z0-9._-]*"
_TAG = r"[A-Za-z0-9][A-Za-z0-9._-]*"
_REFERENCE = re.compile(rf"(?:(?P<namespace>{_SEGMENT})/)?(?P<name>{_SEGMENT})(?::(?P<tag>{_TAG}))?")

INVALID_MODEL_REFERENCE = "invalid_model_reference"
CLOUD_MODEL = "cloud_model"
MODEL_NOT_ALLOWED = "model_not_allowed"
INSUFFICIENT_DISK = "insufficient_disk"
DISK_UNKNOWN = "disk_unknown"


@dataclass(frozen=True)
class ModelReference:
    """A Model_Reference that passed the Reference_Format: ``[namespace/]name[:tag]``."""

    raw: str
    namespace: Optional[str]
    name: str
    tag: Optional[str]

    def __str__(self) -> str:
        return self.raw


def parse_model_reference(raw: object) -> Optional[ModelReference]:
    """The Reference_Format, or ``None``.

    At most 200 characters; one or two path segments and an optional tag; each segment of lowercase letters,
    digits, ``.``, ``_`` and ``-``; the tag may also hold uppercase letters; every part starts with a letter
    or a digit; no host, scheme, whitespace, ``..``, ``@`` or digest.
    """
    if not isinstance(raw, str) or not raw or len(raw) > REFERENCE_MAX_LENGTH or ".." in raw:
        return None
    match = _REFERENCE.fullmatch(raw)
    if match is None:
        return None
    return ModelReference(raw, match.group("namespace"), match.group("name"), match.group("tag"))


def is_cloud_reference(reference: Union[str, ModelReference]) -> bool:
    """A Cloud_Model by its name: it ends in ``:cloud`` or ``-cloud`` (case-insensitive)."""
    return str(reference).lower().endswith(CLOUD_SUFFIXES)


# --- fit and disk -------------------------------------------------------------------------


def fit_status(estimate: Optional[VramEstimate], usable_gb: float, has_gpu: bool) -> FitStatus:
    """Fit_Status of a model estimate on a worker.

    ``too_large`` without a GPU or when the estimate exceeds the usable VRAM; ``unknown_vram`` when there is a
    GPU and no estimate (an estimate with the source ``unknown`` counts as none); ``fits`` otherwise.
    """
    if not has_gpu:
        return TOO_LARGE
    if estimate is None or estimate.source == "unknown" or not math.isfinite(estimate.gb):
        return UNKNOWN_VRAM
    return FITS if estimate.gb <= usable_gb else TOO_LARGE


@dataclass(frozen=True)
class DiskVerdict:
    """``status`` is ``ok`` or ``insufficient``; the three figures are kept for the refusal message."""

    status: Literal["ok", "insufficient"]
    download_bytes: int
    disk_free_bytes: int
    reserve_bytes: int


def disk_verdict(download_bytes: int, disk_free_bytes: int, reserve_bytes: int) -> DiskVerdict:
    """``insufficient`` exactly when ``download + reserve > disk_free``."""
    status = "insufficient" if download_bytes + reserve_bytes > disk_free_bytes else "ok"
    return DiskVerdict(status, download_bytes, disk_free_bytes, reserve_bytes)


# --- push preflight -----------------------------------------------------------------------

WARNING_TOO_LARGE = "too_large"
WARNING_NO_GPU = "no_gpu"
WARNING_UNKNOWN_VRAM = "unknown_vram"
OVERRIDE_REQUIRED = "override_required"


@dataclass(frozen=True)
class Refused:
    """The push is refused whatever the override. ``code`` is the Error_Code."""

    code: str


@dataclass(frozen=True)
class OverrideRequired:
    """``warnings`` are the Fit_Warnings the Admin has not confirmed yet."""

    warnings: tuple[str, ...]
    code: str = OVERRIDE_REQUIRED


@dataclass(frozen=True)
class Accepted:
    """The push may go. ``warnings`` are the Fit_Warnings the Admin confirmed (empty when there is none)."""

    warnings: tuple[str, ...] = ()


PreflightVerdict = Union[Refused, OverrideRequired, Accepted]


def fit_warnings(fit: FitStatus, has_gpu: bool) -> tuple[str, ...]:
    """The Fit_Warning codes of a Fit_Status: ``no_gpu``, ``too_large`` or ``unknown_vram`` (none for ``fits``)."""
    if not has_gpu:
        return (WARNING_NO_GPU,)
    if fit == TOO_LARGE:
        return (WARNING_TOO_LARGE,)
    if fit == UNKNOWN_VRAM:
        return (WARNING_UNKNOWN_VRAM,)
    return ()


def push_preflight_verdict(
    reference: object,
    catalog_state: object,
    fit: FitStatus,
    disk: Optional[DiskVerdict],
    overrides: frozenset[str] = frozenset(),
    *,
    has_gpu: bool = True,
    downloadable: bool = True,
) -> PreflightVerdict:
    """Combine the checks of a push in the documented order.

    1. the Reference_Format (``invalid_model_reference``);
    2. the Cloud_Model rule: a ``:cloud``/``-cloud`` name or a manifest with nothing to download (``cloud_model``);
    3. the Catalog state: ``blocked`` and ``unavailable`` refuse (``model_not_allowed``);
    4. the disk: no figure (``disk_unknown``) or too little (``insufficient_disk``);
    5. the fit: a Fit_Warning needs an Override_Confirmation for each warning, else ``OverrideRequired``.

    ``catalog_state`` is a Catalog state (a string or an enum) or ``None`` for a model the Catalog does not
    know. ``disk`` is ``None`` when the worker could not report its free disk.
    """
    ref = parse_model_reference(reference)
    if ref is None:
        return Refused(INVALID_MODEL_REFERENCE)
    if is_cloud_reference(ref) or not downloadable:
        return Refused(CLOUD_MODEL)
    state = None if catalog_state is None else str(getattr(catalog_state, "value", catalog_state))
    if state in ("blocked", "unavailable"):
        return Refused(MODEL_NOT_ALLOWED)
    if disk is None:
        return Refused(DISK_UNKNOWN)
    if disk.status == "insufficient":
        return Refused(INSUFFICIENT_DISK)
    warnings = fit_warnings(fit, has_gpu)
    missing = tuple(w for w in warnings if w not in overrides)
    if missing:
        return OverrideRequired(missing)
    return Accepted(warnings)


# --- operation state machine --------------------------------------------------------------

OperationState = Literal[
    "preflight_refused", "requested", "downloading", "completed", "failed", "cancelled", "interrupted"
]

STALL_SECONDS = 5 * 60
TIMEOUT_SECONDS = 4 * 60 * 60
RECONNECT_WINDOW_SECONDS = 30 * 60
MAX_RESENDS = 3

ACTIVE_STATES: frozenset[str] = frozenset({"requested", "downloading"})
TERMINAL_STATES: frozenset[str] = frozenset({"preflight_refused", "completed", "failed", "cancelled"})

CODE_STALLED = "stalled"
CODE_TIMEOUT = "timeout"
CODE_WORKER_LOST = "worker_lost"

EventKind = Literal[
    "progress",  # bytes arrived
    "idle",  # ``elapsed`` seconds without progress
    "tick",  # ``elapsed`` seconds since the push started
    "disconnect",  # the worker connection dropped
    "reconnect",  # the worker is back; ``elapsed`` seconds since the interruption
    "sweep",  # periodic check of an interrupted push; ``elapsed`` seconds since the interruption
    "cancel",
    "completed",
    "failed",  # the worker reported a failure; ``code`` says which
    "restart",  # the Gateway restarted
]


@dataclass(frozen=True)
class PushEvent:
    kind: EventKind
    code: Optional[str] = None


@dataclass(frozen=True)
class Transition:
    """The result of one event: the new state, the result code of a ``failed`` state and the resend count.

    ``resend`` is true when the Gateway must send the Model_Push to the worker again.
    """

    state: OperationState
    code: Optional[str] = None
    retries: int = 0
    resend: bool = False


def next_operation_state(
    current: OperationState, event: PushEvent, elapsed: float = 0.0, retries: int = 0
) -> Transition:
    """The Requirement 4 transition table.

    ``elapsed`` is read according to the event: seconds without progress (``idle``), seconds since the push
    started (``tick``), or seconds since the interruption (``reconnect``, ``sweep``). ``retries`` is how many
    times the push was already sent again. A terminal state never changes, and ``interrupted`` is reached
    only from ``requested`` or ``downloading``.
    """
    kind = event.kind
    if current in TERMINAL_STATES:
        return Transition(current, retries=retries)
    if current == "interrupted":
        if kind == "cancel":
            return Transition("cancelled", retries=retries)
        if kind == "reconnect":
            if elapsed <= RECONNECT_WINDOW_SECONDS and retries < MAX_RESENDS:
                return Transition("requested", retries=retries + 1, resend=True)
            return Transition("failed", CODE_WORKER_LOST, retries)
        if kind == "sweep" and elapsed > RECONNECT_WINDOW_SECONDS:
            return Transition("failed", CODE_WORKER_LOST, retries)
        return Transition("interrupted", retries=retries)
    # requested or downloading
    if kind == "progress":
        return Transition("downloading", retries=retries)
    if kind == "idle" and elapsed >= STALL_SECONDS:
        return Transition("failed", CODE_STALLED, retries)
    if kind == "tick" and elapsed >= TIMEOUT_SECONDS:
        return Transition("failed", CODE_TIMEOUT, retries)
    if kind in ("disconnect", "restart"):
        return Transition("interrupted", retries=retries)
    if kind == "cancel":
        return Transition("cancelled", retries=retries)
    if kind == "completed":
        return Transition("completed", retries=retries)
    if kind == "failed":
        return Transition("failed", event.code or "failed", retries)
    return Transition(current, retries=retries)


# --- Allocation replacement ---------------------------------------------------------------


def replace_allocation(
    current: Iterable[Allocation],
    requested: Iterable[str],
    actor: str,
    *,
    worker_id: str = "",
    requested_by: str = "",
) -> tuple[Allocation, ...]:
    """The Allocation rows of a worker after a change by ``actor`` (``"admin"`` or ``"owner"``).

    Both actors replace the whole Allocation, as ``AllocationService.set_allocation`` always did: every
    requested model becomes ``active`` and every other row is dropped. For an Admin (Requirement 6.7, 6.8)
    this includes any row that waited for the Owner (``pending_owner``), so none survives. An Owner's own call
    keeps the semantics of ``worker-model-management`` Requirement 3: active at once, replaces the previous one.
    """
    if actor not in (ADMIN, OWNER):
        raise ValueError("actor must be 'admin' or 'owner'")
    rows = tuple(current)
    owner_worker = worker_id or (rows[0].worker_id if rows else "")
    return tuple(Allocation(owner_worker, model, requested_by, ACTIVE) for model in sorted(set(requested)))


def pending_models(current: Iterable[Allocation]) -> tuple[str, ...]:
    """The models of the rows that still wait for the Owner (``pending_owner``), sorted."""
    return tuple(sorted(a.model for a in current if a.state == PENDING_OWNER))


def accept_pending(current: Iterable[Allocation]) -> tuple[Allocation, ...]:
    """Every ``pending_owner`` row becomes ``active``. With none waiting the rows come back unchanged."""
    rows = tuple(current)
    if not any(a.state == PENDING_OWNER for a in rows):
        return rows
    return tuple(replace(a, state=ACTIVE) if a.state == PENDING_OWNER else a for a in rows)

