"""Model push: pure rules of the Push_Preflight, the operation state machine and the Allocation replacement,
and ``ModelPushService``, the orchestration that uses them.

Every function above the "orchestration" section is pure (no I/O) so that property-based tests cover it.
``ModelPushService`` (the end of the module) runs the preflight, the push, the cancel and the removal of a model on
one worker. It reads the worker (``WorkerSource``), talks to it through the hub (``PushTransport``), keeps the
``model_operations`` rows (``ModelOperationStore``) and audits every step. It only calls the pure functions for the
decisions.

* ``parse_model_reference`` and ``is_cloud_reference``: the Reference_Format and the Cloud_Model rule.
* ``fit_status`` and ``disk_verdict``: the GPU and disk checks of a push.
* ``push_preflight_verdict``: the documented order of the checks (format, cloud, Catalog state, disk, fit).
* ``next_operation_state``: the transition table of Requirement 4.
* ``replace_allocation`` and ``accept_pending``: the Admin_Allocation of Requirement 6.

This module imports ``server.governance.allocation`` at the top. That module imports from here only inside
its methods, so there is no import cycle.
"""

from __future__ import annotations

import logging
import math
import os
import re
from dataclasses import dataclass, replace
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable, Iterable, Literal, Mapping, Optional, Protocol, Sequence, Union

from server.audit import AuditEvent, AuditSink, log_sink
from server.governance.allocation import ACTIVE, ADMIN, OWNER, PENDING_OWNER, Allocation, parse_hardware
from server.governance.model_id import PublicModelId, derive, format as format_public_id
from server.governance.fit import FITS, TOO_LARGE, UNKNOWN_VRAM, FitStatus, required_vram_gb
from server.governance.llamacpp_options import wire_settings
from server.privacy.log_filter import redact_text
from server.workers import protocol as proto
from server.workers.hf_artifacts import (
    ArtifactStore,
    HfArtifact,
    HfResolveError,
    HfResolver,
    INVALID_REVISION,
    valid_revision,
)
from server.workers.model_operations import ModelOperation, ModelOperationStore, PushInProgress
from server.workers.model_registry import (
    GIB,
    MODEL_NOT_FOUND,
    REGISTRY_DISABLED,
    OverheadConfig,
    RegistryError,
    RegistryMetadata,
    RegistryReader,
    VramEstimate,
    estimate_vram,
)

logger = logging.getLogger(__name__)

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
    kind: Literal["ollama", "gguf", "huggingface"] = "ollama"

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


_HF_SEGMENT = r"[A-Za-z0-9][A-Za-z0-9._-]*"
_HF_PREFIX = r"(?:(?:https://)?(?:hf\.co|huggingface\.co)/)"
_HUGGING_FACE = re.compile(
    rf"{_HF_PREFIX}?(?P<namespace>{_HF_SEGMENT})/(?P<name>{_HF_SEGMENT})(?::(?P<tag>{_HF_SEGMENT}))?"
)
_GGUF_FILE = re.compile(rf"(?P<name>{_HF_SEGMENT}\.gguf)", re.IGNORECASE)


def parse_gguf_or_hf_reference(raw: object) -> Optional[ModelReference]:
    """A GGUF file name (``Qwen3-8B-Q4_K_M.gguf``) or a Hugging Face repository (``org/repo[:quant]``, with or
    without the ``hf.co/`` prefix) that the Ollama Reference_Format does not cover, or ``None`` (Requirement 8.4)."""
    if not isinstance(raw, str) or not raw or len(raw) > REFERENCE_MAX_LENGTH or ".." in raw:
        return None
    match = _GGUF_FILE.fullmatch(raw)
    if match is not None:
        return ModelReference(raw, None, match.group("name"), None, "gguf")
    match = _HUGGING_FACE.fullmatch(raw)
    if match is None:
        return None
    return ModelReference(raw, match.group("namespace"), match.group("name"), match.group("tag"), "huggingface")


def resolve_model_reference(raw: object) -> Optional[ModelReference]:
    """The Ollama Reference_Format first, then a GGUF file name or a Hugging Face repository."""
    return parse_model_reference(raw) or parse_gguf_or_hf_reference(raw)


def derive_public_model_id(reference: Union[str, ModelReference]) -> Optional[PublicModelId]:
    """The Public_Model_Id of a reference, or ``None`` when its name lacks family, size or quantization."""
    return derive(str(reference))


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
    allow_gguf: bool = False,
) -> PreflightVerdict:
    """Combine the checks of a push in the documented order.

    1. the Reference_Format (``invalid_model_reference``);
    2. the Cloud_Model rule: a ``:cloud``/``-cloud`` name or a manifest with nothing to download (``cloud_model``);
    3. the Catalog state: ``blocked`` and ``unavailable`` refuse (``model_not_allowed``);
    4. the disk: no figure (``disk_unknown``) or too little (``insufficient_disk``);
    5. the fit: a Fit_Warning needs an Override_Confirmation for each warning, else ``OverrideRequired``.

    ``allow_gguf`` also accepts a GGUF file name or a Hugging Face reference (a push to llama.cpp).
    ``catalog_state`` is a Catalog state (a string or an enum) or ``None`` for a model the Catalog does not
    know. ``disk`` is ``None`` when the worker could not report its free disk.
    """
    ref = resolve_model_reference(reference) if allow_gguf else parse_model_reference(reference)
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
    runtimes: Optional[Mapping[str, str]] = None,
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
    chosen = runtimes or {}
    return tuple(
        Allocation(owner_worker, model, requested_by, ACTIVE, chosen.get(model, "")) for model in sorted(set(requested))
    )


def pending_models(current: Iterable[Allocation]) -> tuple[str, ...]:
    """The models of the rows that still wait for the Owner (``pending_owner``), sorted."""
    return tuple(sorted(a.model for a in current if a.state == PENDING_OWNER))


def accept_pending(current: Iterable[Allocation]) -> tuple[Allocation, ...]:
    """Every ``pending_owner`` row becomes ``active``. With none waiting the rows come back unchanged."""
    rows = tuple(current)
    if not any(a.state == PENDING_OWNER for a in rows):
        return rows
    return tuple(replace(a, state=ACTIVE) if a.state == PENDING_OWNER else a for a in rows)


# --- orchestration ------------------------------------------------------------------------

DEFAULT_STORAGE_RESERVE_GB = 10.0
REMOVAL_TIMEOUT_SECONDS = 5 * 60
WORKER_NOT_FOUND = "worker_not_found"
OPERATION_NOT_FOUND = "operation_not_found"
WORKER_OFFLINE = "worker_offline"
WORKER_REVOKED = "worker_revoked"
RUNTIME_NOT_SUPPORTED = "runtime_not_supported"
AGENT_TOO_OLD = proto.ERROR_AGENT_TOO_OLD
RUNTIME_NOT_SAFE = "runtime_not_safe"
PUSH_IN_PROGRESS = "push_in_progress"
MODEL_ALLOCATED = "model_allocated"
OLLAMA = "ollama"
LLAMACPP = "llamacpp"
VLLM = "vllm"
# The runtimes a push can target, by the kind of reference. An external API backend is never a push target.
PUSH_RUNTIMES: Mapping[str, tuple[str, ...]] = {"ollama": (OLLAMA,), "gguf": (LLAMACPP, VLLM), "huggingface": (LLAMACPP, VLLM)}
PUSH_TARGETS = frozenset(r for names in PUSH_RUNTIMES.values() for r in names)

MESSAGES: Mapping[str, str] = {
    INVALID_MODEL_REFERENCE: "The model reference is not valid.",
    OVERRIDE_REQUIRED: "The model needs an override confirmation for each warning.",
    WORKER_OFFLINE: "The worker is not connected.",
    WORKER_REVOKED: "The worker was removed.",
    RUNTIME_NOT_SUPPORTED: "The worker has no runtime that can install this model.",
    AGENT_TOO_OLD: "The worker agent does not support model push.",
    RUNTIME_NOT_SAFE: "The runtime of the worker that would install this model is not safe to use.",
    PUSH_IN_PROGRESS: "A model push is already running on this worker.",
    INSUFFICIENT_DISK: "The worker does not have enough free disk for this model.",
    DISK_UNKNOWN: "The worker did not report its free disk.",
    CLOUD_MODEL: "A cloud model cannot be installed on a worker.",
    MODEL_NOT_ALLOWED: "The Catalog does not allow this model.",
    MODEL_NOT_FOUND: "The registry does not know this model.",
    MODEL_ALLOCATED: "The model is in the allocation of the worker.",
    WORKER_NOT_FOUND: "Worker not found.",
    OPERATION_NOT_FOUND: "Operation not found.",
}


class PushError(Exception):
    """A refusal with a language-neutral Error_Code (``server.admin.error_codes``) and its figures."""

    def __init__(self, code: str, details: Optional[Mapping[str, Any]] = None) -> None:
        super().__init__(code)
        self.code = code
        self.message = MESSAGES.get(code, code)
        self.details = dict(details or {})


@dataclass(frozen=True)
class PushSettings:
    """Gateway settings of a push. ``PLEIADES_STORAGE_RESERVE_GB`` sets the Storage_Reserve (default 10 GB)."""

    storage_reserve_bytes: int = int(DEFAULT_STORAGE_RESERVE_GB * GIB)
    gpu_reserve_gb: float = 0.0

    @classmethod
    def from_env(cls, env: Optional[Mapping[str, str]] = None) -> "PushSettings":
        env = os.environ if env is None else env
        raw = (env.get("PLEIADES_STORAGE_RESERVE_GB") or "").strip()
        if not raw:
            return cls()
        try:
            value = float(raw)
        except ValueError as exc:
            raise ValueError("PLEIADES_STORAGE_RESERVE_GB must be a number") from exc
        if not math.isfinite(value) or value < 0:
            raise ValueError("PLEIADES_STORAGE_RESERVE_GB must be a number of at least 0")
        return cls(storage_reserve_bytes=int(value * GIB))


@dataclass(frozen=True)
class WorkerSnapshot:
    """What the Gateway stores about one worker (``workers`` row). It never carries a token."""

    id: str
    name: str
    state: str  # online, paused, offline or revoked
    owner_user_id: Optional[str] = None
    agent_version: Optional[str] = None
    capabilities: frozenset[str] = frozenset()
    hardware: Mapping[str, Any] = None  # type: ignore[assignment]
    security: Mapping[str, Any] = None  # type: ignore[assignment]

    def __post_init__(self) -> None:
        object.__setattr__(self, "hardware", dict(self.hardware or {}))
        object.__setattr__(self, "security", dict(self.security or {}))


class WorkerSource(Protocol):
    async def snapshot(self, worker_id: str) -> Optional[WorkerSnapshot]: ...


class PushTransport(Protocol):
    """The part of ``WorkerHub`` that a push uses."""

    def is_connected(self, worker_id: str) -> bool: ...

    def runtimes_of(self, worker_id: str) -> frozenset[str]: ...

    def installed_models(self, worker_id: str) -> Optional[frozenset[str]]: ...

    async def send_model_push(
        self, worker_id: str, model: str, mirror: Optional[str] = None, artifact: Optional[Mapping[str, Any]] = None,
        llamacpp: Optional[Mapping[str, Any]] = None,
    ) -> bool: ...

    async def send_model_push_cancel(self, worker_id: str, model: str) -> bool: ...

    async def send_model_remove(self, worker_id: str, model: str) -> bool: ...


def canonical_reference(reference: str) -> str:
    """The name Ollama lists for a reference: no ``library/`` namespace and an explicit tag (``latest`` by default)."""
    ref = resolve_model_reference(reference)
    if ref is None:
        return reference
    if ref.kind != "ollama":
        return ref.raw
    namespace = "" if ref.namespace in (None, "library") else f"{ref.namespace}/"
    return f"{namespace}{ref.name}:{ref.tag or 'latest'}"


def safe_reference(raw: object) -> str:
    """A reference text that is safe to store, audit and answer with: secrets redacted, at most 200 characters."""
    return redact_text(str(raw))[:REFERENCE_MAX_LENGTH]


@dataclass(frozen=True)
class PreflightResult:
    """The answer of a preflight: the verdict and every figure the Fit_Preview shows.

    ``verdict`` is ``accepted``, ``override_required`` (``pending_warnings`` need a confirmation) or ``refused``
    (``code`` is the Error_Code). ``registry`` is ``ok``, ``disabled``, ``unreachable`` or ``not_found``.
    """

    worker_id: str
    model: str
    verdict: Literal["accepted", "override_required", "refused"]
    code: Optional[str] = None
    warnings: tuple[str, ...] = ()
    pending_warnings: tuple[str, ...] = ()
    fit_status: Optional[str] = None
    download_bytes: Optional[int] = None
    vram_gb: Optional[float] = None
    vram_source: str = "unknown"
    usable_gb: Optional[float] = None
    has_gpu: bool = False
    disk_free_bytes: Optional[int] = None
    storage_reserve_bytes: int = 0
    registry: str = "ok"
    already_installed: bool = False
    catalog_state: Optional[str] = None
    agent_version: Optional[str] = None
    owner_user_id: Optional[str] = None
    details: Mapping[str, Any] = None  # type: ignore[assignment]

    def __post_init__(self) -> None:
        object.__setattr__(self, "details", dict(self.details or {}))

    def body(self) -> dict[str, Any]:
        """The public answer. ``owner_user_id`` is not part of it."""
        return {
            "worker_id": self.worker_id,
            "model": self.model,
            "verdict": self.verdict,
            "code": self.code,
            "warnings": list(self.warnings),
            "pending_warnings": list(self.pending_warnings),
            "fit_status": self.fit_status,
            "download_bytes": self.download_bytes,
            "vram": {"gb": self.vram_gb, "source": self.vram_source},
            "usable_gb": self.usable_gb,
            "has_gpu": self.has_gpu,
            "disk_free_bytes": self.disk_free_bytes,
            "storage_reserve_bytes": self.storage_reserve_bytes,
            "registry": self.registry,
            "already_installed": self.already_installed,
            "catalog_state": self.catalog_state,
            "agent_version": self.agent_version,
            "details": dict(self.details),
        }

    def figures(self) -> dict[str, Any]:
        """The figures of an audit event (flat values only)."""
        return {
            "fit_status": self.fit_status,
            "download_bytes": self.download_bytes,
            "vram_gb": self.vram_gb,
            "vram_source": self.vram_source,
            "usable_gb": self.usable_gb,
            "disk_free_bytes": self.disk_free_bytes,
            "storage_reserve_bytes": self.storage_reserve_bytes,
        }


@dataclass(frozen=True)
class PushOutcome:
    """``started`` (``operation`` is the new push) or ``already_installed`` (nothing was created)."""

    status: Literal["started", "already_installed"]
    operation: Optional[ModelOperation] = None


@dataclass(frozen=True)
class RemoveOutcome:
    """``started`` (``operation`` is the removal) or ``already_absent`` (nothing was created)."""

    status: Literal["started", "already_absent"]
    operation: Optional[ModelOperation] = None


def _reported_ok(security: Mapping[str, Any], names: Iterable[str] = (OLLAMA,)) -> bool:
    """Whether the worker reported at least one of the runtimes in ``names`` as safe."""
    runtimes = security.get("runtimes") if isinstance(security, Mapping) else None
    if not isinstance(runtimes, Mapping):
        return False
    return any(isinstance(runtimes.get(n), Mapping) and runtimes[n].get("ok") is True for n in names)


def _disk_free(hardware: Mapping[str, Any], runtime: Optional[str] = None) -> Optional[int]:
    """Free disk of the volume the model goes to: the figure of ``runtime`` when the worker reports one, else the
    single figure an older worker sends (the Ollama volume)."""
    by_runtime = hardware.get("disk_free_by_runtime")
    value = by_runtime.get(runtime) if runtime is not None and isinstance(by_runtime, Mapping) else None
    if not (isinstance(value, int) and not isinstance(value, bool) and value >= 0):
        value = hardware.get("disk_free_bytes")
    return value if isinstance(value, int) and not isinstance(value, bool) and value >= 0 else None


class ModelPushService:
    """Preflight, push, cancel and removal of models on one worker, plus the hub's progress and connection events.

    ``catalog`` needs ``state_of``, ``get_profile`` and ``announce`` (a ``CatalogService``); ``allocations`` needs
    ``list_for(worker_id)`` (an ``AllocationStore`` or ``AllocationService``).
    """

    def __init__(
        self,
        workers: WorkerSource,
        operations: ModelOperationStore,
        transport: PushTransport,
        registry: RegistryReader,
        catalog: Any,
        allocations: Any,
        *,
        overhead: Optional[OverheadConfig] = None,
        settings: Optional[PushSettings] = None,
        audit: AuditSink = log_sink,
        clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
        hf: Optional[HfResolver] = None,
        artifacts: Optional[ArtifactStore] = None,
    ) -> None:
        self._hf = hf
        self._artifacts = artifacts
        self._workers = workers
        self._ops = operations
        self._transport = transport
        self._registry = registry
        self._catalog = catalog
        self._allocations = allocations
        self._overhead = overhead or OverheadConfig()
        self._settings = settings or PushSettings()
        self._audit = audit
        self._clock = clock

    # -- audit --

    async def _record(
        self, action: str, worker_id: str, actor: str, origin_ip: str, result: str, details: Mapping[str, Any]
    ) -> None:
        try:
            await self._audit(AuditEvent(actor, action, worker_id, origin_ip, result, dict(details)))
        except Exception:  # noqa: BLE001 - an audit failure must not undo a push
            logger.exception("audit of %s failed", action)

    async def _owner_of(self, worker_id: str) -> Optional[str]:
        snap = await self._workers.snapshot(worker_id)
        return snap.owner_user_id if snap is not None else None

    def _details(self, op: ModelOperation, owner: Optional[str], **extra: Any) -> dict[str, Any]:
        details: dict[str, Any] = {"operation_id": op.id, "model": op.model}
        if owner:
            details["owner_user_id"] = owner
        details.update({k: v for k, v in extra.items() if v is not None})
        return details

    # -- preflight --

    def _worker_refusal(self, snap: WorkerSnapshot, ref: Optional[ModelReference] = None) -> Optional[str]:
        """The refusal that depends on the worker (Requirements 2.7-2.9) and, when given, the kind of ``ref``, or ``None``.

        The worker needs a runtime that can install models. The kind of the reference picks it: an Ollama reference goes
        to Ollama, a GGUF file or a Hugging Face repository to llama.cpp or vLLM. External API backends are not targets.
        """
        if snap.state == "revoked":
            return WORKER_REVOKED
        if snap.state == "offline" or not self._transport.is_connected(snap.id):
            return WORKER_OFFLINE
        able = self._transport.runtimes_of(snap.id) & PUSH_TARGETS
        targets = tuple(r for r in PUSH_RUNTIMES[ref.kind] if r in able) if ref is not None else tuple(sorted(able))
        if not targets:
            return RUNTIME_NOT_SUPPORTED
        if proto.CAPABILITY_MODEL_PUSH not in snap.capabilities:
            return AGENT_TOO_OLD
        if not _reported_ok(snap.security, targets):
            return RUNTIME_NOT_SAFE
        return None

    async def preflight(
        self,
        worker_id: str,
        reference: object,
        overrides: Iterable[str] = (),
        *,
        for_push: bool = False,
        revision: Optional[str] = None,
        artifact: Optional[HfArtifact] = None,
    ) -> PreflightResult:
        """Run the Push_Preflight. Raises ``PushError(worker_not_found)`` for an unknown worker only.

        With ``for_push`` the checks that need the registry are skipped when the worker or an Active_Push already
        refuses the request, and an Active_Push is refused with ``push_in_progress``.
        """
        snap = await self._workers.snapshot(worker_id)
        if snap is None:
            raise PushError(WORKER_NOT_FOUND)
        confirmed = frozenset(str(o) for o in overrides) & frozenset((WARNING_TOO_LARGE, WARNING_NO_GPU, WARNING_UNKNOWN_VRAM))
        shown = safe_reference(reference)
        base: dict[str, Any] = {
            "worker_id": worker_id,
            "model": shown,
            "storage_reserve_bytes": self._settings.storage_reserve_bytes,
            "agent_version": snap.agent_version,
            "owner_user_id": snap.owner_user_id,
        }
        ref = resolve_model_reference(reference)
        if ref is None:
            return PreflightResult(verdict="refused", code=INVALID_MODEL_REFERENCE, **base)
        if artifact is None and revision is not None and ref.kind != "ollama":
            try:
                artifact = await self.resolve_artifact(ref.raw, revision)
            except PushError as error:
                return PreflightResult(verdict="refused", code=error.code, **base)
        refusal = self._worker_refusal(snap, ref)
        details: dict[str, Any] = {"agent_version": snap.agent_version or "unknown"} if refusal == AGENT_TOO_OLD else {}
        installed = self._transport.installed_models(worker_id) if refusal is None else None
        already = installed is not None and canonical_reference(ref.raw) in {canonical_reference(n) for n in installed}
        if refusal is None and not already and for_push:
            active = await self._ops.active_push(worker_id)
            if active is not None:
                refusal, details = PUSH_IN_PROGRESS, {"model": active.model, "operation_id": active.id}
        if already:
            return PreflightResult(verdict="accepted", already_installed=True, **base)
        if refusal is not None and for_push:
            return PreflightResult(verdict="refused", code=refusal, details=details, **base)
        # Cheap refusals first: no registry call for a cloud name or a model the Catalog forbids.
        state = await self._catalog.state_of(ref.raw)
        state_name = None if state is None else str(getattr(state, "value", state))
        if refusal is None and (is_cloud_reference(ref) or state_name in ("blocked", "unavailable")):
            code = CLOUD_MODEL if is_cloud_reference(ref) else MODEL_NOT_ALLOWED
            return PreflightResult(verdict="refused", code=code, catalog_state=state_name, **base)
        meta, registry_status = await self._read_registry(ref.raw)
        if registry_status == "not_found":
            return PreflightResult(
                verdict="refused", code=refusal or MODEL_NOT_FOUND, registry=registry_status, catalog_state=state_name,
                details=details, **base,
            )  # fmt: skip
        hardware = parse_hardware(worker_id, snap.hardware)
        has_gpu = bool(hardware.gpus)
        usable = hardware.usable_gb(self._settings.gpu_reserve_gb)
        estimate = await self._estimate(ref.raw, meta)
        if estimate is None and artifact is not None:
            # A GGUF file is loaded whole: its size plus about 10 % for the KV cache and the fixed overhead.
            estimate = VramEstimate(round(artifact.size / GIB * 1.1 + self._overhead.fixed_gib, 3), "registry")
        fit = fit_status(estimate, usable, has_gpu)
        able = self._transport.runtimes_of(worker_id)
        target = next((r for r in PUSH_RUNTIMES[ref.kind] if r in able), None)
        disk_free = _disk_free(snap.hardware, target)  # the volume of the runtime that installs the model
        download = meta.download_bytes if meta is not None else (artifact.size if artifact is not None else None)
        disk = None if disk_free is None else disk_verdict(download or 0, disk_free, self._settings.storage_reserve_bytes)
        figures: dict[str, Any] = dict(
            fit_status=fit, download_bytes=download, vram_gb=None if estimate is None else estimate.gb,
            vram_source="unknown" if estimate is None else estimate.source, usable_gb=usable, has_gpu=has_gpu,
            disk_free_bytes=disk_free, registry=registry_status, catalog_state=state_name,
        )  # fmt: skip
        if refusal is not None:
            return PreflightResult(verdict="refused", code=refusal, details=details, **figures, **base)
        verdict = push_preflight_verdict(
            ref.raw, state_name, fit, disk, confirmed, has_gpu=has_gpu,
            downloadable=True if meta is None else meta.downloadable, allow_gguf=ref.kind != "ollama",
        )  # fmt: skip
        if isinstance(verdict, Refused):
            return PreflightResult(verdict="refused", code=verdict.code, **figures, **base)
        if isinstance(verdict, OverrideRequired):
            warnings = fit_warnings(fit, has_gpu)
            return PreflightResult(
                verdict="override_required", code=OVERRIDE_REQUIRED, warnings=warnings,
                pending_warnings=verdict.warnings, **figures, **base,
            )  # fmt: skip
        return PreflightResult(verdict="accepted", warnings=verdict.warnings, **figures, **base)

    async def _read_registry(self, reference: str) -> tuple[Optional[RegistryMetadata], str]:
        if not self._registry.enabled or parse_model_reference(reference) is None:
            return None, "disabled"  # the registry knows Ollama names, not GGUF files or Hugging Face repositories
        result = await self._registry.lookup(reference)
        if isinstance(result, RegistryError):
            if result.code == MODEL_NOT_FOUND:
                return None, "not_found"
            return None, "disabled" if result.code == REGISTRY_DISABLED else "unreachable"
        return result, "ok"

    async def _estimate(self, reference: str, meta: Optional[RegistryMetadata]) -> Optional[VramEstimate]:
        """The Required_VRAM: the Model_Profile figure first (Requirement 3.21), else the registry estimate."""
        profile = await self._catalog.get_profile(reference)
        figure = required_vram_gb(profile, OLLAMA)
        if figure is not None:
            return VramEstimate(figure, "profile")
        return None if meta is None else estimate_vram(meta, self._overhead)

    # -- Hugging Face artifacts --

    async def resolve_artifact(self, reference: object, revision: object) -> Optional[HfArtifact]:
        """The artifact of a GGUF reference at ``revision``, resolved from the Hugging Face API (never from a Worker).

        ``None`` for an Ollama reference and for a bare GGUF file name (it has no repository to read). Raises ``PushError``
        with ``invalid_revision`` (no or bad commit id), ``model_not_found``, ``hf_file_ambiguous``,
        ``hf_hash_unavailable`` or ``registry_unreachable``.
        """
        ref = resolve_model_reference(reference)
        if ref is None or ref.kind != "huggingface":
            return None
        if not valid_revision(revision):
            raise PushError(INVALID_REVISION)
        if self._hf is None:
            raise PushError("registry_unreachable")
        try:
            return await self._hf.resolve(ref.raw, str(revision))
        except HfResolveError as exc:
            raise PushError(exc.code) from None

    async def approve_artifact(self, reference: object, revision: object, *, actor: str = "") -> HfArtifact:
        """Resolve and store the artifact of a model, so an allocation can send it to a Worker without a push."""
        artifact = await self.resolve_artifact(reference, revision)
        if artifact is None:
            raise PushError(INVALID_MODEL_REFERENCE)
        if self._artifacts is not None:
            await self._artifacts.put(str(reference), artifact, actor)
        return artifact

    # -- push --

    async def push(
        self,
        worker_id: str,
        reference: object,
        overrides: Iterable[str] = (),
        *,
        actor: str,
        origin_ip: str = "",
        revision: Optional[str] = None,
    ) -> PushOutcome:
        """Preflight again (authoritative), create the operation and send ``model_push``.

        Raises ``PushError`` with the refusal code. A refusal is stored as a ``preflight_refused`` operation and
        audited; ``override_required`` is not (the Panel asks the Admin and sends the request again).
        A Hugging Face GGUF reference needs ``revision`` (a commit id): the Gateway resolves the file, its SHA-256
        and its size from Hugging Face, stores them and sends them to the worker.
        """
        artifact = await self.resolve_artifact(reference, revision)
        result = await self.preflight(worker_id, reference, overrides, for_push=True, artifact=artifact)
        if result.verdict == "override_required":
            raise PushError(OVERRIDE_REQUIRED, {"warnings": list(result.pending_warnings), **result.figures()})
        if result.verdict == "refused":
            await self._refuse(result, actor, origin_ip, kind="push")
            raise PushError(result.code or INVALID_MODEL_REFERENCE, {**result.details, **result.figures()})
        if result.already_installed:
            return PushOutcome("already_installed")
        ref = resolve_model_reference(reference)
        if ref is not None and ref.kind == "gguf":
            # A bare file name names no repository: there is nothing to download and no hash to check.
            await self._refuse(replace(result, verdict="refused", code=INVALID_MODEL_REFERENCE), actor, origin_ip, kind="push")
            raise PushError(INVALID_MODEL_REFERENCE, result.figures())
        model = str(reference)
        try:
            op = await self._ops.begin_push(
                worker_id, model, actor, warnings=result.warnings, override=bool(result.warnings), now=self._clock()
            )
        except PushInProgress as busy:
            lost = replace(result, verdict="refused", code=PUSH_IN_PROGRESS, details={"model": busy.operation.model})
            await self._refuse(lost, actor, origin_ip, kind="push")
            raise PushError(PUSH_IN_PROGRESS, {"model": busy.operation.model, "operation_id": busy.operation.id}) from None
        if artifact is not None and self._artifacts is not None:
            await self._artifacts.put(model, artifact, actor)
        await self._record(
            "worker.model_push_requested", worker_id, actor, origin_ip, "success",
            self._details(
                op, result.owner_user_id, warnings=list(result.warnings), override=op.override,
                revision=None if artifact is None else artifact.revision,
                sha256=None if artifact is None else artifact.sha256, **result.figures(),
            ),
        )  # fmt: skip
        if not await self._send_push(worker_id, model, artifact):
            # The worker dropped between the check and the send: the push waits for it like any interrupted push.
            op = await self._transition(op, PushEvent("disconnect")) or op
        return PushOutcome("started", op)

    async def _refuse(self, result: PreflightResult, actor: str, origin_ip: str, *, kind: str) -> None:
        code = result.code or INVALID_MODEL_REFERENCE
        warnings = list(result.pending_warnings or result.warnings)
        details: dict[str, Any] = {"model": result.model, "code": code}
        if result.owner_user_id:
            details["owner_user_id"] = result.owner_user_id
        if kind == "push":
            # A refused push is kept as an operation, so the Activity tab shows it. A refused removal is only audited.
            op = await self._ops.create(
                result.worker_id, kind, result.model, actor, "preflight_refused", warnings=warnings,
                result_code=code, now=self._clock(),
            )  # fmt: skip
            await self._ops.trim(result.worker_id)
            details["operation_id"] = op.id
        details.update({k: v for k, v in {"warnings": warnings, **result.figures()}.items() if v is not None})
        action = "worker.model_push_refused" if kind == "push" else "worker.model_remove_refused"
        await self._record(action, result.worker_id, actor, origin_ip, "failure", details)

    # -- cancel --

    async def cancel(self, worker_id: str, operation_id: int, *, actor: str, origin_ip: str = "") -> ModelOperation:
        """Cancel a push. A finished operation comes back unchanged (cancelling twice is not an error)."""
        op = await self._ops.get(operation_id)
        if op is None or op.worker_id != worker_id or op.kind != "push":
            raise PushError(OPERATION_NOT_FOUND)
        if op.finished:
            return op
        was_active = op.state in ("requested", "downloading")
        saved = await self._transition(op, PushEvent("cancel"))
        if saved is None:
            return await self._ops.get(operation_id) or op
        if was_active:
            await self._transport.send_model_push_cancel(worker_id, op.model)
        await self._record(
            "worker.model_push_cancelled", worker_id, actor, origin_ip, "success",
            self._details(saved, await self._owner_of(worker_id)),
        )  # fmt: skip
        return saved

    # -- removal --

    async def remove(self, worker_id: str, reference: object, *, actor: str, origin_ip: str = "") -> RemoveOutcome:
        """Remove an installed model: refuse an allocated model or the model being downloaded, then ask the worker."""
        snap = await self._workers.snapshot(worker_id)
        if snap is None:
            raise PushError(WORKER_NOT_FOUND)
        base = {
            "worker_id": worker_id, "model": safe_reference(reference), "agent_version": snap.agent_version,
            "owner_user_id": snap.owner_user_id, "storage_reserve_bytes": self._settings.storage_reserve_bytes,
        }  # fmt: skip
        ref = resolve_model_reference(reference)
        code: Optional[str] = INVALID_MODEL_REFERENCE if ref is None else self._worker_refusal(snap, ref)
        details: dict[str, Any] = {}
        if code is None and ref is not None:
            wanted = canonical_reference(ref.raw)
            active = await self._ops.active_push(worker_id)
            if active is not None and canonical_reference(active.model) == wanted:
                code, details = PUSH_IN_PROGRESS, {"model": active.model, "operation_id": active.id}
            elif any(canonical_reference(a.model) == wanted for a in await self._allocations.list_for(worker_id)):
                code = MODEL_ALLOCATED
        if code is not None:
            result = PreflightResult(verdict="refused", code=code, details=details, **base)
            await self._refuse(result, actor, origin_ip, kind="removal")
            raise PushError(code, details)
        assert ref is not None
        installed = self._transport.installed_models(worker_id)
        if installed is not None and canonical_reference(ref.raw) not in {canonical_reference(n) for n in installed}:
            return RemoveOutcome("already_absent")
        op = await self._ops.create(worker_id, "removal", str(reference), actor, "requested", now=self._clock())
        await self._record(
            "worker.model_remove_requested", worker_id, actor, origin_ip, "success", self._details(op, snap.owner_user_id)
        )
        if not await self._transport.send_model_remove(worker_id, str(reference)):
            failed = await self._finish(op, "failed", WORKER_OFFLINE)
            await self._record(
                "worker.model_remove_failed", worker_id, actor, origin_ip, "failure",
                self._details(failed or op, snap.owner_user_id, code=WORKER_OFFLINE),
            )  # fmt: skip
            raise PushError(WORKER_OFFLINE)
        return RemoveOutcome("started", op)

    # -- state changes --

    async def _transition(
        self, op: ModelOperation, event: PushEvent, elapsed: float = 0.0
    ) -> Optional[ModelOperation]:
        """Apply the Requirement 4 transition table and save the result (``None`` when the row already ended)."""
        now = self._clock()
        step = next_operation_state(op.state, event, elapsed, op.retries)  # type: ignore[arg-type]
        changes: dict[str, Any] = {"state": step.state, "retries": step.retries}
        if step.state == "interrupted" and op.state != "interrupted":
            changes["interrupted_at"] = now
        if step.state == "requested":
            changes.update(interrupted_at=None, progress_at=now)
        if step.state in TERMINAL_STATES:
            changes.update(finished_at=now, result_code=step.code)
        saved = await self._ops.save(replace(op, **changes))
        if saved is not None and saved.finished:
            await self._ops.trim(saved.worker_id)
        return saved

    async def _finish(self, op: ModelOperation, state: str, code: Optional[str]) -> Optional[ModelOperation]:
        saved = await self._ops.save(replace(op, state=state, result_code=code, finished_at=self._clock()))
        if saved is not None:
            await self._ops.trim(saved.worker_id)
        return saved

    # -- hub events (ModelOperationHandler) --

    @staticmethod
    def _same_model(op: ModelOperation, model: str) -> bool:
        return canonical_reference(op.model) == canonical_reference(model)

    async def on_progress(self, worker_id: str, progress: proto.ModelPushProgress) -> None:
        op = await self._ops.active_push(worker_id)
        if op is None or not self._same_model(op, progress.model):
            return
        step = next_operation_state(op.state, PushEvent("progress"), 0.0, op.retries)  # type: ignore[arg-type]
        await self._ops.save(
            replace(
                op, state=step.state, bytes_done=progress.bytes_done, bytes_total=progress.bytes_total,
                progress_at=self._clock(),
            )  # fmt: skip
        )

    async def on_push_result(self, worker_id: str, result: proto.ModelPushResult) -> None:
        op = await self._ops.active_push(worker_id)
        if op is None or not self._same_model(op, result.model):
            return  # for example a push that was cancelled here a moment ago
        event = {
            "completed": PushEvent("completed"),
            "cancelled": PushEvent("cancel"),
        }.get(result.status, PushEvent("failed", result.code or "failed"))
        saved = await self._transition(op, event)
        if saved is None:
            return
        owner = await self._owner_of(worker_id)
        if saved.state == "completed":
            await self._record(
                "worker.model_push_completed", worker_id, saved.requested_by, "", "success",
                self._details(saved, owner, size_bytes=result.size_bytes),
            )  # fmt: skip
            await self._register_in_catalog(worker_id, saved, result.size_bytes)
        elif saved.state == "failed":
            await self._record(
                "worker.model_push_failed", worker_id, saved.requested_by, "", "failure",
                self._details(saved, owner, code=saved.result_code),
            )  # fmt: skip
        elif saved.state == "cancelled":
            await self._record(
                "worker.model_push_cancelled", worker_id, saved.requested_by, "", "success", self._details(saved, owner)
            )

    async def _register_in_catalog(self, worker_id: str, op: ModelOperation, size_bytes: Optional[int]) -> None:
        """A model the Catalog does not know enters it as ``pending_approval`` with the estimate marked provisional
        (Requirement 6.5). A known model is left as it is. The Allocation is never touched (Requirement 2.12)."""
        try:
            ref = resolve_model_reference(op.model)
            if ref is None:
                return
            # A GGUF file or a Hugging Face repository is published under its Public_Model_Id (Requirements 8.1, 8.4).
            public = derive_public_model_id(ref) if ref.kind != "ollama" else None
            name = format_public_id(public) if public is not None else ref.raw
            if await self._catalog.state_of(name) is not None:
                return
            meta, _ = await self._read_registry(ref.raw)
            estimate = None if meta is None else estimate_vram(meta, self._overhead)
            await self._catalog.announce(
                name, OLLAMA, vram_gb=None if estimate is None else estimate.gb, size_bytes=size_bytes,
                worker_id=worker_id, family=None if public is None else public.family,
                quantization=None if public is None else public.quantization,
            )  # fmt: skip
            if ref.kind != "ollama" and public is None:
                # Requirement 8.5: the model stays pending_approval and an administrator must give the identifier.
                await self._record(
                    "worker.model_public_id_required", worker_id, op.requested_by, "", "success",
                    self._details(op, await self._owner_of(worker_id), model=safe_reference(ref.raw)),
                )  # fmt: skip
        except Exception:  # noqa: BLE001 - the push is done; the worker announces the model on its own too
            logger.exception("a pushed model could not be registered in the Catalog")

    async def on_remove_result(self, worker_id: str, result: proto.ModelRemoveResult) -> None:
        for op in await self._ops.pending_removals(worker_id):
            if not self._same_model(op, result.model):
                continue
            done = result.status == "completed"
            saved = await self._finish(op, "completed" if done else "failed", None if done else (result.code or "failed"))
            if saved is not None:
                await self._record(
                    "worker.model_remove_completed" if done else "worker.model_remove_failed", worker_id,
                    saved.requested_by, "", "success" if done else "failure",
                    self._details(saved, await self._owner_of(worker_id), code=saved.result_code),
                )  # fmt: skip

    async def on_worker_disconnected(self, worker_id: str) -> None:
        """An Active_Push becomes ``interrupted`` (Requirement 4.7); a removal that was sent fails (``worker_lost``)."""
        active = await self._ops.active_push(worker_id)
        if active is not None and active.state in ("requested", "downloading"):
            await self._transition(active, PushEvent("disconnect"))
        for removal in await self._ops.pending_removals(worker_id):
            await self._fail_removal(removal, CODE_WORKER_LOST)

    async def on_worker_connected(self, worker_id: str) -> None:
        """Send an interrupted push again, at most 3 times within 30 minutes of the interruption (4.8, 4.9, 4.11)."""
        op = await self._ops.active_push(worker_id)
        if op is None or op.state != "interrupted":
            return
        saved = await self._transition(op, PushEvent("reconnect"), self._since_interruption(op))
        if saved is None:
            return
        if saved.state == "failed":
            await self._fail_push_audit(saved)
        elif saved.state == "requested" and not await self._send_push(worker_id, saved.model, await self._stored_artifact(saved.model)):
            await self._transition(saved, PushEvent("disconnect"))

    async def _stored_artifact(self, model: str) -> Optional[HfArtifact]:
        ref = resolve_model_reference(model)
        if self._artifacts is None or ref is None or ref.kind == "ollama":
            return None
        return await self._artifacts.get(model)

    async def _send_push(self, worker_id: str, model: str, artifact: Optional[HfArtifact]) -> bool:
        """Send ``model_push``. ``artifact`` goes only when there is one, so a transport without the argument still works."""
        if artifact is None:
            return await self._transport.send_model_push(worker_id, model, self._registry.mirror)
        settings = await self._llamacpp_settings(model)
        if not settings:
            return await self._transport.send_model_push(worker_id, model, self._registry.mirror, artifact.to_wire())
        return await self._transport.send_model_push(worker_id, model, self._registry.mirror, artifact.to_wire(), llamacpp=settings)

    async def _llamacpp_settings(self, model: str) -> dict[str, Any]:
        """The llama.cpp build and server defaults of the model profile (a GGUF push only); empty when the profile sets none."""
        try:
            profile = await self._catalog.get_profile(model)
        except Exception:  # noqa: BLE001 - the push still goes out with the official build
            return {}
        if profile is None:
            return {}
        return wire_settings(getattr(profile, "llamacpp_build", None), getattr(profile, "llamacpp_options", None))

    def _since_interruption(self, op: ModelOperation) -> float:
        since = op.interrupted_at or op.started_at
        return max(0.0, (self._clock() - since).total_seconds())

    async def on_boot(self) -> None:
        """The Gateway restarted: every Active_Push is ``interrupted`` and every sent removal failed (Requirement 4.10)."""
        now = self._clock()
        for op in await self._ops.active_pushes():
            if op.state in ("requested", "downloading"):
                await self._transition(op, PushEvent("restart"))
            elif op.interrupted_at is None:
                await self._ops.save(replace(op, interrupted_at=now))
        for removal in await self._ops.pending_removals():
            await self._fail_removal(removal, CODE_WORKER_LOST)

    async def sweep(self, now: datetime) -> None:
        """Backstop of the worker's own limits: a push that stalls (5 min) or runs too long (4 h) fails, an interrupted
        push past its 30-minute window fails, and a removal nobody answered fails."""
        for op in await self._ops.active_pushes():
            if op.state == "interrupted":
                since = op.interrupted_at or op.started_at
                saved = await self._transition(op, PushEvent("sweep"), max(0.0, (now - since).total_seconds()))
                if saved is not None and saved.state == "failed":
                    await self._fail_push_audit(saved)
                continue
            idle = max(0.0, (now - (op.progress_at or op.started_at)).total_seconds())
            running = max(0.0, (now - op.started_at).total_seconds())
            for event, elapsed in ((PushEvent("idle"), idle), (PushEvent("tick"), running)):
                if next_operation_state(op.state, event, elapsed, op.retries).state == op.state:  # type: ignore[arg-type]
                    continue
                saved = await self._transition(op, event, elapsed)
                if saved is not None and saved.state == "failed":
                    await self._transport.send_model_push_cancel(op.worker_id, op.model)
                    await self._fail_push_audit(saved)
                break
        for removal in await self._ops.pending_removals():
            if (now - removal.started_at).total_seconds() >= REMOVAL_TIMEOUT_SECONDS:
                await self._fail_removal(removal, CODE_TIMEOUT)

    async def _fail_push_audit(self, op: ModelOperation) -> None:
        await self._record(
            "worker.model_push_failed", op.worker_id, "system", "", "failure",
            self._details(op, await self._owner_of(op.worker_id), code=op.result_code),
        )  # fmt: skip

    async def _fail_removal(self, op: ModelOperation, code: str) -> None:
        saved = await self._finish(op, "failed", code)
        if saved is not None:
            await self._record(
                "worker.model_remove_failed", op.worker_id, "system", "", "failure",
                self._details(saved, await self._owner_of(op.worker_id), code=code),
            )  # fmt: skip

    # -- reads for the Panel --

    async def operations(self, worker_id: str, limit: int = 50) -> list[ModelOperation]:
        return await self._ops.list_for(worker_id, limit)

    async def active_push(self, worker_id: str) -> Optional[ModelOperation]:
        return await self._ops.active_push(worker_id)

    async def active_pushes(self) -> list[ModelOperation]:
        return await self._ops.active_pushes()

