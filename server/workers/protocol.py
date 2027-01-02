"""Messages of the worker WebSocket (``/pleiades/worker/ws``, port 4001).

Every message is one JSON object with a ``type``. This module only validates and normalizes
what a worker sends. It does not touch the network or the database.

worker -> server: ``hello``, ``heartbeat``, ``ready``, ``chunk``, ``done``, ``error``, ``preempted``, ``safety_event``.
server -> worker: ``assign``, ``cancel``, ``preempt``, ``policy``, ``model_fit``, ``model_push``, ``model_push_cancel``,
``model_remove``.

Also worker -> server: ``model_push_progress``, ``model_push_result``, ``model_remove_result``, ``agent_update_status``.

``hello`` carries ``capabilities``. A worker that lacks ``model_push``, ``auto_update`` or ``timed_pause`` is refused
with ``agent_too_old`` (see ``missing_capabilities``): there is no other provision for an older build.

``assign`` of a job that already produced output carries ``resume``: ``{"text", "reasoning", "next_seq", "chunks"}``.
The worker continues the answer after ``text`` and numbers its ``chunk`` messages from ``next_seq``
(see ``docs/architecture.md``).

A malformed message raises ``ProtocolError``. An unknown ``type`` is not an error here: the
caller ignores it, so a newer worker can send messages an older server does not know.
"""

from __future__ import annotations

import json
import math
from dataclasses import dataclass, field
from typing import Any, Mapping, Optional

SUPPORTED_RUNTIMES = ("ollama", "vllm", "llamacpp")
MODEL_STATES = ("serving", "loaded", "authorized", "installed", "unavailable")
FIT_BASES = ("gpu",)  # GPU only: no CPU or Vulkan value exists
SAFETY_STATES = ("ok", "degraded", "cooldown")
MAX_SAFETY_DETAIL_BYTES = 4096
MODES = ("strict", "warn_only")
MAX_MESSAGE_BYTES = 4 * 1024 * 1024
MAX_MODELS = 500
MAX_GPUS = 64
MAX_NAME = 200
MAX_TEXT = 200
MAX_CONCURRENCY = 256
MAX_CAPACITY = 256

# worker -> server
HELLO = "hello"
HEARTBEAT = "heartbeat"
READY = "ready"
CHUNK = "chunk"
DONE = "done"
ERROR = "error"
PREEMPTED = "preempted"
JOB_EVENT_TYPES = frozenset({CHUNK, DONE, ERROR, PREEMPTED})

# server -> worker
ASSIGN = "assign"
CANCEL = "cancel"
PREEMPT = "preempt"
POLICY = "policy"
MODEL_FIT = "model_fit"  # server -> worker: the VRAM each model needs on this worker and the usable VRAM
SAFETY_EVENT = "safety_event"  # worker -> server: ``{kind, model?, detail?}``; optional, ignored by a server that predates it
ERROR_MODEL_OFFLOADED = "model_offloaded"  # ``error`` code: the model spilled out of GPU memory (retryable)
MAX_BYTES = 10**15


BENCHMARK_RESULT = "benchmark_result"  # worker -> server, answer to ``benchmark`` (also the body of the HTTP route)
BENCHMARK = "benchmark"  # server -> worker: measure one model when no job is running
MAX_BENCHMARK_LEVELS = 16


ALLOCATION = "allocation"  # server -> worker: the models this worker must serve
MODELS = "models"  # worker -> server: the models the worker announces now (after it applied an allocation)
ALLOCATION_RESULT = "allocation_result"  # worker -> server: what happened to each allocated model
MAX_ALLOCATION_MODELS = 64
ALLOCATION_STATUSES = ("ready", "refused", "failed")


MODEL_PUSH = "model_push"  # server -> worker: ``{model, mirror?, artifact?}``
MODEL_PUSH_PROGRESS = "model_push_progress"  # worker -> server: ``{model, bytes_done, bytes_total}``
MODEL_PUSH_RESULT = "model_push_result"  # worker -> server: ``{model, status, code?, size_bytes?}``
MODEL_PUSH_CANCEL = "model_push_cancel"  # server -> worker: ``{model}``
MODEL_REMOVE = "model_remove"  # server -> worker: ``{model}``
MODEL_REMOVE_RESULT = "model_remove_result"  # worker -> server: ``{model, status, code?}``
AGENT_UPDATE_STATUS = "agent_update_status"  # worker -> server: ``{state, target_version?, result?, code?}``
# server -> worker: ``{paused, paused_by?, duration_seconds?, paused_until?, remaining_seconds?, server_time}``. It follows
# ``hello`` before the first ``ready`` takes effect and again on every change of the Pause_State.
PAUSE_STATE = "pause_state"
TOKEN_ROTATE = "token_rotate"  # server -> worker: ``{token, overlap_ends_at, expires_at?}``; the worker saves the token
PUSH_RESULT_STATUSES = ("completed", "failed", "cancelled")
REMOVE_RESULT_STATUSES = ("completed", "failed")
UPDATE_STATES = ("updating", "current", "failed", "rolled_back")

CAPABILITY_MODEL_PUSH = "model_push"
CAPABILITY_AUTO_UPDATE = "auto_update"
CAPABILITY_TIMED_PAUSE = "timed_pause"
REQUIRED_CAPABILITIES = (CAPABILITY_MODEL_PUSH, CAPABILITY_AUTO_UPDATE, CAPABILITY_TIMED_PAUSE)
MAX_CAPABILITIES = 20
MAX_CAPABILITY_LENGTH = 50
MAX_VERSION_LENGTH = 50
ERROR_AGENT_TOO_OLD = "agent_too_old"


class ProtocolError(ValueError):
    """The message does not follow the protocol."""


@dataclass(frozen=True)
class AllocationOutcome:
    model: str
    status: str  # ready, refused (source not allowed) or failed
    code: Optional[str] = None


def parse_allocation_result(message: Mapping[str, Any]) -> tuple[AllocationOutcome, ...]:
    raw = message.get("models") or []
    if not isinstance(raw, list) or len(raw) > MAX_ALLOCATION_MODELS:
        raise ProtocolError("models must be a list of at most %d items" % MAX_ALLOCATION_MODELS)
    outcomes = []
    for item in raw:
        if not isinstance(item, Mapping):
            raise ProtocolError("each model must be an object")
        status = item.get("status")
        if status not in ALLOCATION_STATUSES:
            raise ProtocolError("status must be one of: " + ", ".join(ALLOCATION_STATUSES))
        outcomes.append(
            AllocationOutcome(
                _text(item.get("model"), "model", limit=MAX_NAME, required=True) or "",
                status,
                _text(item.get("code"), "code", limit=100),
            )
        )
    return tuple(outcomes)


def parse_models(message: Mapping[str, Any]) -> tuple["AnnouncedModel", ...]:
    """The ``models`` message: the same model objects as ``hello``."""
    raw = message.get("models") or []
    if not isinstance(raw, list) or len(raw) > MAX_MODELS:
        raise ProtocolError("models must be a list of at most %d items" % MAX_MODELS)
    models: dict[tuple[str, str], AnnouncedModel] = {}
    for item in raw:
        model = _model(item)
        models[(model.name, model.runtime)] = model
    return tuple(models.values())


@dataclass(frozen=True)
class AnnouncedModel:
    name: str
    runtime: str
    loaded: bool = False
    max_concurrency: int = 1
    family: Optional[str] = None
    size_b: Optional[float] = None
    quantization: Optional[str] = None
    context_window: Optional[int] = None
    capabilities: Mapping[str, bool] = field(default_factory=dict)
    vram_gb: Optional[float] = None
    size_bytes: Optional[int] = None  # runtime-reported size, used for a provisional VRAM figure
    format: Optional[str] = None  # for example ``gguf``
    context_loaded: Optional[int] = None  # context length the loaded model was started with
    fit_basis: Optional[str] = None  # ``gpu`` or absent
    state: Optional[str] = None  # one of MODEL_STATES, or absent (an unknown value is dropped)


@dataclass(frozen=True)
class InstalledModel:
    """One model of the Installed_Inventory (``GET /api/tags`` of the local Ollama)."""

    name: str
    size_bytes: Optional[int] = None


@dataclass(frozen=True)
class LoadedModel:
    """A model resident in the runtime: ``size_vram_bytes < size_bytes`` means part of it sits in RAM."""

    name: str
    size_bytes: int
    size_vram_bytes: int


@dataclass(frozen=True)
class Hello:
    worker_id: Optional[str]
    version: str
    runtimes: tuple[str, ...]
    models: tuple[AnnouncedModel, ...]
    security: dict[str, Any]
    mode: str
    hardware: dict[str, Any]
    capabilities: frozenset[str] = frozenset()
    installed: Optional[tuple["InstalledModel", ...]] = None  # Installed_Inventory; None when the worker sent none
    runtime_info: tuple["RuntimeInfo", ...] = ()  # details of the runtimes, when the worker sent objects


@dataclass(frozen=True)
class RuntimeInfo:
    """One runtime of ``hello.runtimes`` (an object form; a bare name gives only ``name``)."""

    name: str
    version: Optional[str] = None
    managed: Optional[bool] = None
    backend: Optional[str] = None
    status: Optional[str] = None
    builds: tuple[Mapping[str, str], ...] = ()  # llama.cpp builds installed side by side: variant, version, commit


@dataclass(frozen=True)
class SafetyEvent:
    kind: str
    model: Optional[str] = None
    detail: Mapping[str, Any] = field(default_factory=dict)


MAX_BUILDS = 8


def parse_builds(raw: Any) -> tuple[Mapping[str, str], ...]:
    """``builds`` of a ``hello.runtimes`` object: up to ``MAX_BUILDS`` entries of short texts. Anything else is dropped."""
    if not isinstance(raw, list):
        return ()
    builds: list[Mapping[str, str]] = []
    for item in raw[:MAX_BUILDS]:
        if not isinstance(item, Mapping):
            continue
        entry = {
            key: " ".join(str(item[key]).split())[:MAX_VERSION_LENGTH * 2]
            for key in ("variant", "version", "commit")
            if isinstance(item.get(key), str) and item[key].strip()
        }
        if entry.get("variant"):
            builds.append(entry)
    return tuple(builds)


def parse_runtimes(raw: Any) -> tuple[tuple[str, ...], tuple[RuntimeInfo, ...]]:
    """``hello.runtimes``: a list of names or a list of objects. Unsupported runtimes are dropped, not errors."""
    if raw is None:
        return (), ()
    if not isinstance(raw, list):
        raise ProtocolError("runtimes must be a list")
    infos: dict[str, RuntimeInfo] = {}
    for item in raw[:MAX_MODELS]:
        if isinstance(item, str):
            item = {"name": item}
        if not isinstance(item, Mapping):
            raise ProtocolError("each runtime must be a name or an object")
        name = item.get("name")
        if not isinstance(name, str) or name not in SUPPORTED_RUNTIMES:
            continue
        managed = item.get("managed")
        infos.setdefault(
            name,
            RuntimeInfo(
                name,
                _text(item.get("version"), "version", limit=MAX_VERSION_LENGTH),
                managed if isinstance(managed, bool) else None,
                _text(item.get("backend"), "backend", limit=50),
                _text(item.get("status"), "status", limit=50),
                parse_builds(item.get("builds")),
            ),
        )
    return tuple(infos), tuple(infos.values())


def clean_safety(raw: Any) -> Optional[dict[str, Any]]:
    """The optional ``safety`` object of ``heartbeat`` and ``policy``: ``{state, ...}``. Unknown fields are dropped."""
    if raw is None:
        return None
    if not isinstance(raw, Mapping):
        raise ProtocolError("safety must be an object")
    result: dict[str, Any] = {}
    state = raw.get("state")
    if state is not None:
        if state not in SAFETY_STATES:
            raise ProtocolError("safety state must be one of: " + ", ".join(SAFETY_STATES))
        result["state"] = state
    for key in ("free_vram_gb", "reserve_gb", "resume_gb", "cooldown_seconds"):
        value = _number(raw.get(key), key)
        if value is not None:
            result[key] = value
    return result


def parse_safety_event(message: Mapping[str, Any]) -> SafetyEvent:
    detail = message.get("detail") or {}
    if not isinstance(detail, Mapping):
        raise ProtocolError("detail must be an object")
    if len(json.dumps(detail, default=str)) > MAX_SAFETY_DETAIL_BYTES:
        raise ProtocolError("detail is too large")
    return SafetyEvent(
        _text(message.get("kind"), "kind", limit=100, required=True) or "",
        _text(message.get("model"), "model", limit=MAX_NAME),
        dict(detail),
    )


def missing_capabilities(hello: "Hello") -> tuple[str, ...]:
    """The required capabilities the worker did not report, in the documented order."""
    return tuple(c for c in REQUIRED_CAPABILITIES if c not in hello.capabilities)


def agent_too_old_reason(hello: "Hello") -> str:
    """Close reason of a refused ``hello``: the Error_Code and the Agent_Version (``unknown`` when it sent none)."""
    return f"{ERROR_AGENT_TOO_OLD} version={hello.version or 'unknown'}"


def parse_capabilities(raw: Any) -> frozenset[str]:
    """``capabilities`` of ``hello``: at most 20 entries of at most 50 characters. A missing field is empty."""
    if raw is None:
        return frozenset()
    if not isinstance(raw, list):
        raise ProtocolError("capabilities must be a list")
    names: list[str] = []
    for item in raw[:MAX_CAPABILITIES]:
        if not isinstance(item, str):
            raise ProtocolError("each capability must be a string")
        name = item.strip()[:MAX_CAPABILITY_LENGTH]
        if name:
            names.append(name)
    return frozenset(names)


@dataclass(frozen=True)
class Heartbeat:
    load: Optional[float]
    hardware: Optional[dict[str, Any]]
    loaded_models: Optional[frozenset[str]]
    security: Optional[dict[str, Any]]
    security_warning: Optional[str]
    loaded: Optional[tuple[LoadedModel, ...]] = None  # None: an older worker that does not report residency
    safety: Optional[dict[str, Any]] = None


@dataclass(frozen=True)
class JobEvent:
    """A message about one job. ``data`` holds the fields of the message without ``type`` and ``job_id``."""

    type: str
    worker_id: str
    job_id: str
    data: dict[str, Any]


@dataclass(frozen=True)
class BenchmarkLevel:
    """One concurrency level of a model measurement. When ``fits`` is false, ``peak_vram_gb`` is the free VRAM."""

    concurrency: int
    fits: bool
    tokens_per_second: Optional[float]
    ttft_p50_ms: Optional[float]
    ttft_p95_ms: Optional[float]
    peak_vram_gb: Optional[float]


@dataclass(frozen=True)
class BenchmarkResult:
    model: str
    runtime: Optional[str]
    levels: tuple[BenchmarkLevel, ...]
    error: Optional[str]  # set when the worker could not measure; ``levels`` is empty then


def parse_benchmark_result(message: Mapping[str, Any]) -> BenchmarkResult:
    model = _text(message.get("model"), "model", limit=MAX_NAME, required=True) or ""
    error = _text(message.get("error"), "error", limit=100)
    runtime = message.get("runtime")
    if runtime is not None and runtime not in SUPPORTED_RUNTIMES:
        raise ProtocolError("runtime must be one of: " + ", ".join(SUPPORTED_RUNTIMES))
    raw_levels = message.get("levels") or []
    if not isinstance(raw_levels, list) or len(raw_levels) > MAX_BENCHMARK_LEVELS:
        raise ProtocolError("levels must be a list of at most %d items" % MAX_BENCHMARK_LEVELS)
    levels: dict[int, BenchmarkLevel] = {}
    for raw in raw_levels:
        if not isinstance(raw, Mapping):
            raise ProtocolError("each level must be an object")
        fits = raw.get("fits", True)
        if not isinstance(fits, bool):
            raise ProtocolError("fits must be a boolean")
        level = BenchmarkLevel(
            concurrency=_integer(raw.get("concurrency"), "concurrency", minimum=1, maximum=MAX_CONCURRENCY),
            fits=fits,
            tokens_per_second=_number(raw.get("tokens_per_second"), "tokens_per_second"),
            ttft_p50_ms=_number(raw.get("ttft_p50_ms"), "ttft_p50_ms"),
            ttft_p95_ms=_number(raw.get("ttft_p95_ms"), "ttft_p95_ms"),
            peak_vram_gb=_number(raw.get("peak_vram_gb"), "peak_vram_gb"),
        )
        levels[level.concurrency] = level
    if error is None and not levels:
        raise ProtocolError("levels is required")
    if error is None and runtime is None:
        raise ProtocolError("runtime is required")
    return BenchmarkResult(model, runtime, tuple(levels[k] for k in sorted(levels)), error)


def parse_message(raw: str | bytes) -> dict[str, Any]:
    """Decode one frame. Raises ``ProtocolError`` unless it is a JSON object with a string ``type``."""
    size = len(raw)
    if size > MAX_MESSAGE_BYTES:
        raise ProtocolError("message too large")
    try:
        message = json.loads(raw)
    except (ValueError, UnicodeDecodeError):
        raise ProtocolError("message is not valid JSON") from None
    if not isinstance(message, dict) or not isinstance(message.get("type"), str):
        raise ProtocolError("message must be an object with a string type")
    return message


def _text(value: Any, what: str, *, limit: int = MAX_TEXT, required: bool = False) -> Optional[str]:
    if value is None:
        if required:
            raise ProtocolError(f"{what} is required")
        return None
    if not isinstance(value, str):
        raise ProtocolError(f"{what} must be a string")
    clean = " ".join(value.split())
    if required and not clean:
        raise ProtocolError(f"{what} is required")
    return clean[:limit] or None


def _number(value: Any, what: str, *, minimum: float = 0.0, maximum: float = 1e9) -> Optional[float]:
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        raise ProtocolError(f"{what} must be a number")
    if not minimum <= value <= maximum:
        raise ProtocolError(f"{what} is out of range")
    return float(value)


def _integer(value: Any, what: str, *, minimum: int, maximum: int, default: Optional[int] = None) -> int:
    if value is None:
        if default is None:
            raise ProtocolError(f"{what} is required")
        return default
    if isinstance(value, bool) or not isinstance(value, int):
        raise ProtocolError(f"{what} must be an integer")
    if not minimum <= value <= maximum:
        raise ProtocolError(f"{what} is out of range")
    return value


def clean_hardware(raw: Any) -> dict[str, Any]:
    """``{"gpus": [{"name", "vram_total_gb", "vram_free_gb"}], "cpu_threads"?, "ram_total_gb"?}``."""
    if raw is None:
        return {"gpus": []}
    if not isinstance(raw, Mapping):
        raise ProtocolError("hardware must be an object")
    gpus_raw = raw.get("gpus") or []
    if not isinstance(gpus_raw, list) or len(gpus_raw) > MAX_GPUS:
        raise ProtocolError("hardware.gpus must be a list of at most %d items" % MAX_GPUS)
    gpus = []
    for item in gpus_raw:
        if not isinstance(item, Mapping):
            raise ProtocolError("each GPU must be an object")
        total = _number(item.get("vram_total_gb"), "vram_total_gb") or 0.0
        free = _number(item.get("vram_free_gb"), "vram_free_gb")
        free = total if free is None else min(free, total)
        gpus.append({"name": _text(item.get("name"), "GPU name") or "", "vram_total_gb": total, "vram_free_gb": free})
    result: dict[str, Any] = {"gpus": gpus}
    for key in ("cpu_threads", "ram_total_gb"):
        value = _number(raw.get(key), key)
        if value is not None:
            result[key] = value
    # Free space of the volume that holds the Ollama models (Disk_Free). Absent when the worker cannot tell.
    disk_free = _optional_bytes(raw.get("disk_free_bytes"), "disk_free_bytes")
    if disk_free is not None:
        result["disk_free_bytes"] = disk_free
    # Free space of the volume that stores the models of each runtime (for llama.cpp, its own models folder).
    by_runtime = raw.get("disk_free_by_runtime")
    if isinstance(by_runtime, Mapping):
        figures = {r: _optional_bytes(by_runtime.get(r), "disk_free_by_runtime") for r in SUPPORTED_RUNTIMES}
        result["disk_free_by_runtime"] = {r: v for r, v in figures.items() if v is not None}
    return result


def clean_security(raw: Any) -> dict[str, Any]:
    """``{"runtimes": {"<runtime>": {"ok": bool, "issues": [str]}}}``. Anything else is dropped."""
    if raw is None:
        return {"runtimes": {}}
    if not isinstance(raw, Mapping):
        raise ProtocolError("security must be an object")
    runtimes: dict[str, Any] = {}
    reports = raw.get("runtimes") or {}
    if not isinstance(reports, Mapping):
        raise ProtocolError("security.runtimes must be an object")
    for runtime, report in reports.items():
        if runtime not in SUPPORTED_RUNTIMES:
            continue
        if not isinstance(report, Mapping) or not isinstance(report.get("ok"), bool):
            raise ProtocolError("each security report needs a boolean ok")
        issues = report.get("issues") or []
        if not isinstance(issues, list):
            raise ProtocolError("security issues must be a list")
        runtimes[runtime] = {
            "ok": report["ok"],
            "issues": [s for s in (_text(i, "issue") for i in issues[:20] if isinstance(i, str)) if s],
        }
    return {"runtimes": runtimes}


def _model(raw: Any) -> AnnouncedModel:
    if not isinstance(raw, Mapping):
        raise ProtocolError("each model must be an object")
    runtime = raw.get("runtime")
    if runtime not in SUPPORTED_RUNTIMES:
        raise ProtocolError("runtime must be one of: " + ", ".join(SUPPORTED_RUNTIMES))
    loaded = raw.get("loaded", False)
    if not isinstance(loaded, bool):
        raise ProtocolError("loaded must be a boolean")
    caps = raw.get("capabilities") or {}
    if not isinstance(caps, Mapping):
        raise ProtocolError("capabilities must be an object")
    context = raw.get("context_window")
    loaded_context = raw.get("context_loaded")
    fit_basis, state = raw.get("fit_basis"), raw.get("state")
    return AnnouncedModel(
        name=_text(raw.get("name"), "model name", limit=MAX_NAME, required=True) or "",
        runtime=runtime,
        loaded=loaded,
        max_concurrency=_integer(raw.get("max_concurrency"), "max_concurrency", minimum=1, maximum=MAX_CONCURRENCY, default=1),
        family=_text(raw.get("family"), "family"),
        size_b=_number(raw.get("size_b"), "size_b"),
        quantization=_text(raw.get("quantization"), "quantization"),
        context_window=None if context is None else _integer(context, "context_window", minimum=1, maximum=10**8),
        capabilities={str(k): bool(v) for k, v in list(caps.items())[:20] if isinstance(v, bool)},
        vram_gb=_number(raw.get("vram_gb"), "vram_gb"),
        size_bytes=_optional_bytes(raw.get("size_bytes"), "size_bytes"),
        format=_text(raw.get("format"), "format", limit=50),
        context_loaded=None if loaded_context is None else _integer(loaded_context, "context_loaded", minimum=1, maximum=10**8),
        fit_basis=fit_basis if fit_basis in FIT_BASES else None,
        state=state if state in MODEL_STATES else None,
    )


def _optional_bytes(value: Any, what: str) -> Optional[int]:
    if value is None:
        return None
    return _integer(value, what, minimum=0, maximum=MAX_BYTES)


def parse_loaded(raw: Any) -> Optional[tuple[LoadedModel, ...]]:
    """``[{"name", "size_bytes", "size_vram_bytes"}]``. The Ollama keys ``size`` and ``size_vram`` are accepted too."""
    if raw is None:
        return None
    if not isinstance(raw, list) or len(raw) > MAX_MODELS:
        raise ProtocolError("loaded must be a list of at most %d items" % MAX_MODELS)
    models: dict[str, LoadedModel] = {}
    for item in raw:
        if not isinstance(item, Mapping):
            raise ProtocolError("each loaded model must be an object")
        size = item.get("size_bytes", item.get("size"))
        vram = item.get("size_vram_bytes", item.get("size_vram"))
        name = _text(item.get("name"), "loaded model name", limit=MAX_NAME, required=True) or ""
        models[name] = LoadedModel(
            name,
            _integer(size, "size_bytes", minimum=0, maximum=MAX_BYTES),
            _integer(vram, "size_vram_bytes", minimum=0, maximum=MAX_BYTES),
        )
    return tuple(models.values())


def model_fit_message(usable_gb: float, models: list[Mapping[str, Any]]) -> dict[str, Any]:
    """Server -> worker ``model_fit``: ``models`` items are ``{"model", "required_gb", "status"}``."""
    return {"type": MODEL_FIT, "usable_gb": usable_gb, "models": [dict(m) for m in models]}


def policy_body(
    models: list[Mapping[str, Any]],
    *,
    registry_mirror: Optional[str] = None,
    auto_update_enabled: bool = True,
    update_check_seconds: Optional[int] = None,
    update_bound_seconds: Optional[int] = None,
    safety: Optional[Mapping[str, Any]] = None,
) -> dict[str, Any]:
    """Body of the ``policy`` message. ``registry_mirror`` is a host name only, never a credential.

    ``safety`` is the flat object of the safety settings (``SafetyConfig.policy_object``); it is omitted when unset.

    ``update_check_seconds`` (how often the agent reads the Bundle_Manifest) and ``update_bound_seconds`` (how long
    an updated agent may take to connect before the install rolls back) are sent only when the Gateway sets them;
    the agent has its own defaults (one hour, five minutes).
    """
    body: dict[str, Any] = {"models": [dict(m) for m in models], "auto_update_enabled": bool(auto_update_enabled)}
    if registry_mirror:
        body["registry_mirror"] = registry_mirror
    if update_check_seconds is not None:
        body["update_check_seconds"] = int(update_check_seconds)
    if update_bound_seconds is not None:
        body["update_bound_seconds"] = int(update_bound_seconds)
    if safety:
        body["safety"] = dict(safety)
    return body


def model_push_message(
    model: str, mirror: Optional[str] = None, artifact: Optional[Mapping[str, Any]] = None, llamacpp: Optional[Mapping[str, Any]] = None
) -> dict[str, Any]:
    """Server -> worker ``model_push``. The registry host is the Gateway's Registry_Mirror, never a request value.

    ``artifact`` is the revision, file, SHA-256 and size the Gateway resolved from Hugging Face for a GGUF model.
    """
    message: dict[str, Any] = {"type": MODEL_PUSH, "model": model}
    if mirror:
        message["mirror"] = mirror
    if artifact:
        message["artifact"] = dict(artifact)
    if llamacpp:  # ``llamacpp_build`` and ``llamacpp_options`` of the model profile, only what it sets
        for key in ("llamacpp_build", "llamacpp_options"):
            if llamacpp.get(key):
                message[key] = llamacpp[key]
    return message


def model_push_cancel_message(model: str) -> dict[str, Any]:
    return {"type": MODEL_PUSH_CANCEL, "model": model}


def model_remove_message(model: str) -> dict[str, Any]:
    return {"type": MODEL_REMOVE, "model": model}


def token_rotate_message(token: str, overlap_ends_at: str, expires_at: Optional[str] = None) -> dict[str, Any]:
    """The new Worker_Token. It works at once; the old one works until ``overlap_ends_at`` (ISO 8601)."""
    message: dict[str, Any] = {"type": TOKEN_ROTATE, "token": token, "overlap_ends_at": overlap_ends_at}
    if expires_at is not None:
        message["expires_at"] = expires_at
    return message


@dataclass(frozen=True)
class ModelPushProgress:
    model: str
    bytes_done: int
    bytes_total: int


@dataclass(frozen=True)
class ModelPushResult:
    model: str
    status: str  # completed, failed or cancelled
    code: Optional[str] = None
    size_bytes: Optional[int] = None
    installed: Optional[tuple[InstalledModel, ...]] = None  # the updated Installed_Inventory, when sent


@dataclass(frozen=True)
class ModelRemoveResult:
    model: str
    status: str  # completed or failed
    code: Optional[str] = None
    installed: Optional[tuple[InstalledModel, ...]] = None


@dataclass(frozen=True)
class AgentUpdateStatus:
    state: str
    target_version: Optional[str] = None
    result: Optional[str] = None
    code: Optional[str] = None


def _status(message: Mapping[str, Any], allowed: tuple[str, ...]) -> str:
    status = message.get("status")
    if status not in allowed:
        raise ProtocolError("status must be one of: " + ", ".join(allowed))
    return status


def parse_model_push_progress(message: Mapping[str, Any]) -> ModelPushProgress:
    done = _integer(message.get("bytes_done"), "bytes_done", minimum=0, maximum=MAX_BYTES)
    total = _integer(message.get("bytes_total"), "bytes_total", minimum=0, maximum=MAX_BYTES)
    return ModelPushProgress(
        _text(message.get("model"), "model", limit=MAX_NAME, required=True) or "", min(done, total) if total else done, total
    )


def parse_model_push_result(message: Mapping[str, Any]) -> ModelPushResult:
    return ModelPushResult(
        _text(message.get("model"), "model", limit=MAX_NAME, required=True) or "",
        _status(message, PUSH_RESULT_STATUSES),
        _text(message.get("code"), "code", limit=100),
        _optional_bytes(message.get("size_bytes"), "size_bytes"),
        parse_installed(message.get("installed")),
    )


def parse_model_remove_result(message: Mapping[str, Any]) -> ModelRemoveResult:
    return ModelRemoveResult(
        _text(message.get("model"), "model", limit=MAX_NAME, required=True) or "",
        _status(message, REMOVE_RESULT_STATUSES),
        _text(message.get("code"), "code", limit=100),
        parse_installed(message.get("installed")),
    )


def parse_installed(raw: Any) -> Optional[tuple[InstalledModel, ...]]:
    """The Installed_Inventory: ``[{"name", "size_bytes"?}]`` (a bare name is accepted too). ``None`` when absent."""
    if raw is None:
        return None
    if not isinstance(raw, list) or len(raw) > MAX_MODELS:
        raise ProtocolError("installed must be a list of at most %d items" % MAX_MODELS)
    models: dict[str, InstalledModel] = {}
    for item in raw:
        if isinstance(item, str):
            item = {"name": item}
        if not isinstance(item, Mapping):
            raise ProtocolError("each installed model must be an object")
        name = _text(item.get("name"), "installed model name", limit=MAX_NAME, required=True) or ""
        models[name] = InstalledModel(name, _optional_bytes(item.get("size_bytes"), "size_bytes"))
    return tuple(models.values())


def parse_agent_update_status(message: Mapping[str, Any]) -> AgentUpdateStatus:
    state = message.get("state")
    if state not in UPDATE_STATES:
        raise ProtocolError("state must be one of: " + ", ".join(UPDATE_STATES))
    return AgentUpdateStatus(
        state,
        _text(message.get("target_version"), "target_version", limit=MAX_VERSION_LENGTH),
        _text(message.get("result"), "result", limit=100),
        _text(message.get("code"), "code", limit=100),
    )


def parse_hello(message: Mapping[str, Any]) -> Hello:
    models_raw = message.get("models") or []
    if not isinstance(models_raw, list) or len(models_raw) > MAX_MODELS:
        raise ProtocolError("models must be a list of at most %d items" % MAX_MODELS)
    models: dict[tuple[str, str], AnnouncedModel] = {}
    for raw in models_raw:
        model = _model(raw)
        models[(model.name, model.runtime)] = model
    mode = message.get("mode", "strict")
    if mode not in MODES:
        raise ProtocolError("mode must be strict or warn_only")
    runtime_names, runtime_info = parse_runtimes(message.get("runtimes"))
    return Hello(
        worker_id=_text(message.get("worker_id"), "worker_id"),
        version=_text(message.get("version"), "version", limit=50) or "",
        runtimes=runtime_names,
        models=tuple(models.values()),
        security=clean_security(message.get("security")),
        mode=mode,
        hardware=clean_hardware(message.get("hardware")),
        capabilities=parse_capabilities(message.get("capabilities")),
        installed=parse_installed(message.get("installed")),
        runtime_info=runtime_info,
    )


def parse_heartbeat(message: Mapping[str, Any]) -> Heartbeat:
    loaded = message.get("loaded_models")
    if loaded is not None and (not isinstance(loaded, list) or not all(isinstance(m, str) for m in loaded)):
        raise ProtocolError("loaded_models must be a list of names")
    warning = message.get("security_warning")
    return Heartbeat(
        load=_number(message.get("load"), "load", maximum=1e6),
        hardware=clean_hardware(message["hardware"]) if message.get("hardware") is not None else None,
        loaded_models=None if loaded is None else frozenset(loaded),
        security=clean_security(message["security"]) if message.get("security") is not None else None,
        security_warning=_text(warning, "security_warning", limit=500) if isinstance(warning, str) else None,
        loaded=parse_loaded(message.get("loaded")),
        safety=clean_safety(message.get("safety")),
    )


def parse_ready(message: Mapping[str, Any]) -> int:
    """Number of jobs the worker accepts now (its free slots)."""
    return _integer(message.get("capacity"), "capacity", minimum=0, maximum=MAX_CAPACITY)


def ready_paused(message: Mapping[str, Any]) -> bool:
    """Whether the worker is paused. A worker with every slot in use is busy, not paused.

    The worker says so in ``paused``. An older worker sends only ``capacity``, and then ``0`` means paused.
    """
    paused = message.get("paused")
    if paused is None:
        return parse_ready(message) == 0
    if not isinstance(paused, bool):
        raise ProtocolError("paused must be a boolean")
    return paused


MAX_TOOL_CALLS = 32
MAX_TOOL_ARGUMENTS = 200_000


def _tool_calls(calls: Any) -> list[dict[str, Any]]:
    """Tool calls of a chunk, in OpenAI format. Anything else is a protocol error."""
    if not isinstance(calls, list) or len(calls) > MAX_TOOL_CALLS:
        raise ProtocolError("tool_calls must be a short list")
    checked = []
    for position, call in enumerate(calls):
        function = call.get("function") if isinstance(call, Mapping) else None
        if not isinstance(function, Mapping):
            raise ProtocolError("tool_calls items need a function")
        name, arguments = function.get("name"), function.get("arguments", "")
        if not isinstance(name, str) or not name or len(name) > 200:
            raise ProtocolError("tool call name is invalid")
        if not isinstance(arguments, str) or len(arguments) > MAX_TOOL_ARGUMENTS:
            raise ProtocolError("tool call arguments must be a JSON string")
        call_id = call.get("id")
        checked.append(
            {
                "index": _integer(call.get("index", position), "index", minimum=0, maximum=MAX_TOOL_CALLS),
                "id": call_id[:100] if isinstance(call_id, str) and call_id else f"call_{position}",
                "type": "function",
                "function": {"name": name, "arguments": arguments},
            }
        )
    return checked


def parse_job_event(message: Mapping[str, Any], worker_id: str) -> JobEvent:
    kind = message["type"]
    job_id = _text(message.get("job_id"), "job_id", limit=100, required=True) or ""
    data: dict[str, Any]
    if kind == CHUNK:
        delta = message.get("delta", "")
        # ``reasoning`` is the name the runtime contract uses; ``reasoning_delta`` is the older name.
        reasoning = message.get("reasoning_delta", message.get("reasoning", ""))
        if not isinstance(delta, str) or not isinstance(reasoning, str):
            raise ProtocolError("delta and reasoning must be strings")
        if not reasoning:
            # A runtime may name it ``reasoning_content`` or ``thinking``; ``normalize_delta`` picks the first non-empty one.
            from server.provider.reasoning import normalize_delta  # noqa: PLC0415

            _, reasoning = normalize_delta(message)
        data = {"seq": _integer(message.get("seq"), "seq", minimum=0, maximum=2**31 - 1), "delta": delta, "reasoning_delta": reasoning}
        calls = message.get("tool_calls")
        if calls is not None:
            data["tool_calls"] = _tool_calls(calls)
    elif kind == DONE:
        usage = message.get("usage") or {}
        if not isinstance(usage, Mapping):
            raise ProtocolError("usage must be an object")
        data = {
            "finish_reason": _text(message.get("finish_reason"), "finish_reason", limit=50) or "stop",
            "usage": {
                key: _integer(usage.get(key), key, minimum=0, maximum=2**31 - 1, default=0)
                for key in ("prompt_tokens", "completion_tokens")
            },
        }
    elif kind == ERROR:
        retryable = message.get("retryable", False)
        if not isinstance(retryable, bool):
            raise ProtocolError("retryable must be a boolean")
        data = {
            "code": _text(message.get("code"), "code", limit=100, required=True),
            "message": _text(message.get("message"), "message", limit=500),
            "retryable": retryable,
        }
    elif kind == PREEMPTED:
        data = {"seq": _integer(message.get("seq"), "seq", minimum=-1, maximum=2**31 - 1)}
    else:  # pragma: no cover - the caller checks JOB_EVENT_TYPES
        raise ProtocolError("not a job message")
    return JobEvent(kind, worker_id, job_id, data)
