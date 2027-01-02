"""The worker agent: one outbound WebSocket to the server, with reconnection.

The agent announces its models with ``hello``, tells the server how many jobs it accepts with ``ready``, and
runs every ``assign`` on the local runtime, streaming the answer back as ``chunk`` messages. Prompts and
answers only live in memory. They are never logged and never written to disk.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import random
import time
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Optional
from urllib.parse import urlsplit, urlunsplit

import websockets
from websockets.exceptions import ConnectionClosed, InvalidStatus

from runtimes.base import ModelMemory, RuntimeStreamError
from runtimes.llamacpp import LlamaCppAdapter
from runtimes.llamacpp_args import InvalidOptions, clean_options, context_cap
from runtimes.llamacpp_install import InstallError
from runtimes.llamacpp_plan import DEFAULT_CEILING as DEFAULT_CONTEXT_CEILING
from runtimes.llamacpp_plan import DEFAULT_MIN_CONTEXT, PlanError, build_load_plan
from runtimes.model_fetch import FetchError, ModelFetcher
from runtimes.manager import RuntimeManager
from runtimes.ollama import OllamaRuntime
from runtimes.preference import choose_runtime
from runtimes.registry import RuntimeRegistry
from runtimes.vllm import VllmRuntime

from . import auto_update, state
from .pause import pause_active, record_from_gateway
from .allocation import (
    DEFAULT_SOURCES,
    DEFAULT_VLLM_START_TIMEOUT,
    FAILED,
    READY,
    REFUSED,
    AllocationRefusedError,
    VllmProcesses,
    check_source,
    parse_command,
    parse_sources,
    install_through_contract,
    refuse_cloud_model,
)
from .model_push import (
    DEFAULT_DISK_FLOOR_BYTES,
    INSTALL_CAPABILITY,
    ModelOperations,
    find_installed,
    installed_inventory,
    push_refusal,
    reference_kind,
    valid_mirror,
)
from .gpu_only import OFFLOADED_REASON, fits_fully_in_vram, loaded_model_action, serving_decision
from .gpu_planner import effective_usable_gb, plan_load, reported_free_gb
from .vram_planner import INSUFFICIENT_VRAM, fits, vram_budget
from .vram_policy import SafetyConfig, SafetyMachine
from .benchmark import BenchmarkError, run_benchmark
from .proxy import server_proxy_url
from .security import validate_runtime_security
from .owner_use import (
    MIN_SWAP_INTERVAL_SECONDS,
    OWNER_IDLE_SECONDS,
    POLL_SECONDS,
    Action,
    ActivityState,
    LoadedInfo,
    Observation,
    SwapDecision,
    decide_swap,
    foreign_models,
    ready_capacity,
    update_activity,
)
from .safety_settings import SafetySettings
from .system_info import collect_hardware, disk_free_bytes, disk_free_bytes, gpu_memory_gb, gpu_temperature_c, gpu_utilization
from .tls import (
    TLS_FAILURE_WAIT_SECONDS,
    InsecureServerUrlError,
    certificate_error,
    check_server_url,
    context_for,
    tls_failure_limit,
)

logger = logging.getLogger("pleiades.worker")

WS_PATH = "/pleiades/worker/ws"
# The Agent_Version. It equals ``version`` in worker/pyproject.toml, which is the version of the Worker_Bundle in
# the Bundle_Manifest (scripts/build-worker-bundle.py refuses to build when they differ). A change that must reach the
# fleet raises this number: an agent updates itself only to a version higher than its own.
VERSION = "1.1.2"
# What this build supports. The Gateway refuses a ``hello`` that lacks any of the first three (``agent_too_old``); the others are optional and extra names are accepted.
CAPABILITIES = (
    "model_push",
    "auto_update",
    "timed_pause",
    "runtimes_contract",
    "llamacpp",
    "safety_event",
    "token_rotate",
    "local_api",
    "reasoning_chunks",
)
HEARTBEAT_SECONDS = 15
CONTROL_POLL_SECONDS = 1.0
MIN_BACKOFF, MAX_BACKOFF = 1.0, 30.0
CLOSE_REPLACED = 4000
MAX_CONCURRENCY = 256
_GIB = 1024**3


# Capability an adapter lists when it reports the video memory of each loaded model (``memory()``). The Worker checks
# GPU-only placement and plans loads only for such adapters.
VRAM_REPORT = "vram_report"
# The safety thresholds (poll interval, free video memory, readings, thermal limit) are in ``SafetySettings``.
LLAMACPP_SUPERVISE_SECONDS = 5.0
MAX_SAFETY_EVENTS = 50  # queued events kept while the connection is down
MAX_EVENT_MODEL = 200


def _can(adapter, capability: str) -> bool:
    """Whether the adapter lists ``capability`` (an adapter without ``capabilities()`` lists none)."""
    try:
        return capability in adapter.capabilities()
    except Exception:  # noqa: BLE001
        return False


class FatalError(Exception):
    """The agent must stop instead of retrying (for example the server refused the token)."""


@dataclass
class RuntimeSettings:
    ollama_url: str = "http://127.0.0.1:11434"
    vllm_url: str = "http://127.0.0.1:8001"
    vllm_api_key: str = field(default="", repr=False)
    hf_token: str = field(default="", repr=False)  # Hugging Face token for gated GGUF repositories; never logged
    runtime: str = "auto"  # auto, ollama or vllm
    mode: str = "strict"  # strict or warn_only
    max_concurrency: int = 1  # default per model
    model_concurrency: dict[str, int] = field(default_factory=dict)  # per-model overrides
    models: tuple[str, ...] = ()  # empty: announce every model the runtime lists
    timeout_seconds: int = 600
    model_sources: tuple[str, ...] = DEFAULT_SOURCES  # where an allocation may download models from
    vllm_command: list[str] = field(default_factory=lambda: ["vllm"])
    vllm_start_timeout: float = DEFAULT_VLLM_START_TIMEOUT
    owner_unload: bool = False  # opt-in: unload the Owner's own idle models (Requirement 3.4)
    owner_idle_seconds: int = OWNER_IDLE_SECONDS  # idle time before that unload
    safety: SafetySettings = field(default_factory=SafetySettings)  # Requirements 5.8, 5.10, 5.11

    def limit_for(self, model: str) -> int:
        """Jobs this worker runs at the same time for ``model``."""
        return self.model_concurrency.get(model, self.max_concurrency)

    def total_capacity(self, models: list[str]) -> int:
        """Jobs the worker runs at once: the highest per-model limit, so one GPU is not split across models."""
        return max([self.max_concurrency, *(self.limit_for(m) for m in models)])

    @classmethod
    def from_env(cls, config: dict[str, Any]) -> "RuntimeSettings":
        """Environment variables win over the saved settings."""

        def pick(env: str, key: str, default: Any) -> Any:
            return os.environ.get(env) or config.get(key) or default

        models = os.environ.get("PLEIADES_WORKER_MODELS")
        listed = [m.strip() for m in models.split(",")] if models is not None else list(config.get("models") or [])
        try:
            concurrency = int(pick("PLEIADES_MAX_CONCURRENCY", "max_concurrency", 1))
        except ValueError:
            concurrency = 1
        return cls(
            model_concurrency=_model_concurrency(os.environ.get("PLEIADES_MODEL_CONCURRENCY"), config.get("model_concurrency")),
            ollama_url=pick("OLLAMA_URL", "ollama_url", cls.ollama_url),
            vllm_url=pick("PLEIADES_VLLM_URL", "vllm_url", cls.vllm_url),
            vllm_api_key=os.environ.get("PLEIADES_VLLM_API_KEY", ""),
            hf_token=(os.environ.get("PLEIADES_HF_TOKEN") or "").strip() or _saved_text(config.get("hf_token")),
            runtime=str(pick("PLEIADES_WORKER_RUNTIME", "runtime", "auto")).lower(),
            mode=str(pick("PLEIADES_WORKER_MODE", "mode", "strict")).lower(),
            max_concurrency=max(1, min(MAX_CONCURRENCY, concurrency)),
            models=tuple(m for m in listed if m),
            model_sources=parse_sources(os.environ.get("PLEIADES_MODEL_SOURCES")),
            vllm_command=parse_command(os.environ.get("PLEIADES_VLLM_COMMAND")),
            vllm_start_timeout=_float_env("PLEIADES_VLLM_START_TIMEOUT", DEFAULT_VLLM_START_TIMEOUT),
            owner_unload=_flag(os.environ.get("PLEIADES_OWNER_UNLOAD"), config.get("owner_unload")),
            owner_idle_seconds=max(1, int(_float_env("PLEIADES_OWNER_IDLE_SECONDS", float(config.get("owner_idle_seconds") or OWNER_IDLE_SECONDS)))),
            safety=SafetySettings.from_sources(config),
        )


def _saved_text(value: Any) -> str:
    """A text setting from the settings file, or an empty string."""
    return value.strip() if isinstance(value, str) else ""
def _model_concurrency(env: Optional[str], saved: Any) -> dict[str, int]:
    """``model=limit`` pairs from the environment (comma separated) or the saved settings. Bad entries are dropped."""
    pairs: list[tuple[str, Any]] = []
    if env:
        pairs = [tuple(item.rsplit("=", 1)) for item in env.split(",") if "=" in item]  # type: ignore[misc]
    elif isinstance(saved, dict):
        pairs = list(saved.items())
    limits: dict[str, int] = {}
    for name, value in pairs:
        try:
            limit = int(value)
        except (TypeError, ValueError):
            continue
        if str(name).strip() and limit >= 1:
            limits[str(name).strip()] = min(MAX_CONCURRENCY, limit)
    return limits


def websocket_url(server_url: str) -> str:
    parts = urlsplit(server_url.strip().rstrip("/"))
    scheme = {"http": "ws", "https": "wss"}.get(parts.scheme, parts.scheme)
    return urlunsplit((scheme, parts.netloc, parts.path.rstrip("/") + WS_PATH, "", ""))


def _flag(env: Optional[str], saved: Any) -> bool:
    """An opt-in switch: the environment wins over the saved setting, and only an explicit yes turns it on."""
    value = env if env not in (None, "") else saved
    return str(value).strip().lower() in ("1", "true", "yes", "on")


def _float_env(name: str, default: float) -> float:
    try:
        value = float(os.environ.get(name, ""))
    except ValueError:
        return default
    return value if value > 0 else default


def build_ollama(settings: RuntimeSettings) -> OllamaRuntime:
    """The Ollama adapter. The agent decides when the Owner has been idle, so the adapter only needs the opt-in."""
    return OllamaRuntime(settings.ollama_url, owner_unload_enabled=settings.owner_unload, owner_idle_limit_seconds=0.0)


def build_registry(
    settings: RuntimeSettings, vllm: Optional[VllmRuntime] = None, ollama: Optional[OllamaRuntime] = None
) -> RuntimeRegistry:
    return RuntimeRegistry(
        {
            "ollama": ollama or build_ollama(settings),
            "vllm": vllm or VllmRuntime(settings.vllm_url, settings.vllm_api_key or None),
        },
        mode=settings.runtime,
    )


def _runtime_urls(settings: RuntimeSettings) -> dict[str, str]:
    return {"ollama": settings.ollama_url, "vllm": settings.vllm_url}


def security_reports(settings: RuntimeSettings, registry: RuntimeRegistry) -> dict[str, dict[str, Any]]:
    """``{"runtimes": {name: {"ok", "issues"}}}`` for the active runtimes, in the wire format."""
    reports: dict[str, Any] = {}
    for adapter in registry.active_runtimes():
        raw = validate_runtime_security(
            adapter, _runtime_urls(settings)[adapter.name], strict=settings.mode == "strict", check_proxy=True
        )
        reports[adapter.name] = {"ok": bool(raw["safe_to_use"]), "issues": list(raw["warnings"])[:20]}
        if getattr(adapter, "managed_models", None) and not raw["endpoint_valid"]:
            # Only the processes this worker started answer. They listen on loopback and need an API key.
            reports[adapter.name] = {"ok": True, "issues": []}
    return {"runtimes": reports}


def announceable(name: str, cloud_models: frozenset[str] = frozenset()) -> bool:
    """Cloud models run on a remote service, so a worker never announces them.

    A model is cloud when the runtime reported it as remote (``cloud_models``) or its name ends in ``:cloud`` or ``-cloud``.
    """
    return name not in cloud_models and not name.endswith((":cloud", "-cloud"))


def announce(
    settings: RuntimeSettings,
    registry: RuntimeRegistry,
    security: dict[str, Any],
    allocation: Optional[set[str]] = None,
) -> list[dict[str, Any]]:
    """The models to announce. In strict mode a runtime that is not safe announces nothing.

    ``allocation`` is the set the server allocated to this worker. ``None`` means the worker is not managed.
    """
    models: list[dict[str, Any]] = []
    seen: set[str] = set()
    for adapter in registry.active_runtimes():
        if settings.mode == "strict" and not security["runtimes"].get(adapter.name, {}).get("ok", False):
            continue
        cloud = getattr(adapter, "cloud_models", None) or frozenset()
        for name in registry.models_for(adapter.name):
            if name in seen or not announceable(name, cloud) or (settings.models and name not in settings.models):
                continue
            if allocation is not None and not _allocated(name, allocation):
                continue
            seen.add(name)
            entry: dict[str, Any] = {"name": name, "runtime": adapter.name, "loaded": False, "max_concurrency": settings.limit_for(name)}
            size = (getattr(adapter, "model_sizes", None) or {}).get(name)
            if isinstance(size, int) and size > 0:
                entry["size_bytes"] = size
            models.append(entry)
    return models


def _allocated(name: str, allocation: set[str]) -> bool:
    """Ollama lists ``name:latest`` for a model pulled as ``name``."""
    return name in allocation or (name.endswith(":latest") and name[: -len(":latest")] in allocation)


class Agent:
    def __init__(self, server_url: str, token: str, name: str, settings: RuntimeSettings, worker_id: Optional[str] = None) -> None:
        try:
            check_server_url(server_url)
        except InsecureServerUrlError as exc:
            raise FatalError(str(exc)) from None
        self.url = websocket_url(server_url)
        self._tls_failures = 0
        self._token = token
        self.name = name
        self.worker_id = worker_id
        self.settings = settings
        self.policy: dict[str, Any] = {}
        self.stop = asyncio.Event()
        self._jobs: dict[str, asyncio.Task] = {}
        self._seq: dict[str, int] = {}
        self._announced: dict[str, str] = {}  # model -> runtime name
        self._job_model: dict[str, str] = {}  # job id -> model, for the per-model limit
        self._registry: Optional[RuntimeRegistry] = None
        self._last_capacity: Optional[tuple[int, bool]] = None  # (free slots, paused) of the last ``ready``
        self._connected_since: Optional[float] = None
        self._last_error = ""
        self._benchmark_task: Optional[asyncio.Task] = None
        self._allocation: Optional[set[str]] = None  # models the server allocated; None: not managed
        self._allocation_runtimes: dict[str, str] = {}  # runtime the Admin named per model; absent: the Worker's preference
        self._allocation_task: Optional[asyncio.Task] = None
        self._allocation_llamacpp: dict[str, tuple[Any, Any]] = {}  # llama.cpp build and server defaults per model (from the Gateway)
        self._allocation_artifacts: dict[str, Any] = {}  # approved revision, hash and size per GGUF model (from the Gateway)
        self._allocation_slots: dict[str, int] = {}  # the allocation's max concurrency per model: the llama.cpp slots
        self._llama_contexts: dict[str, tuple[int, Optional[int]]] = {}  # model -> (context per slot, model window) announced
        self._context_ceiling = DEFAULT_CONTEXT_CEILING  # ``policy.safety.context_ceiling``
        self._min_context = DEFAULT_MIN_CONTEXT  # ``policy.safety.min_context``
        self._security: dict[str, Any] = {"runtimes": {}}
        self._model_fit: dict[str, Any] = {}  # latest ``model_fit`` message from the gateway
        self._load_lock = asyncio.Lock()  # one load plan at a time
        self._pull_lock = asyncio.Lock()  # one download at a time: a Model_Push and the pull of an Allocation share it
        self.registry_mirror: Optional[str] = None  # the Registry_Mirror host of the latest ``policy``, if any
        self.auto_update_enabled = True
        self._draining = False  # an update is ready: no new job, the running ones finish (capacity 0, not paused)
        self._updater = auto_update.default_updater(
            version=VERSION,
            server_url=server_url,
            send=self._send,
            blocked=self._update_blocked,
            running_jobs=lambda: len(self._jobs),
            set_draining=self._set_draining,
            request_stop=self.stop.set,
        )
        self._hardware_dirty = False  # a push or a removal changed the disk: the next heartbeat carries the hardware report
        self._model_ops = ModelOperations(
            ollama_url=settings.ollama_url,
            send=self._send,
            pull_lock=self._pull_lock,
            is_busy=self._model_in_use,
            is_allocated=self._in_allocation,
            registry_mirror=lambda: self.registry_mirror,
            on_change=self._models_changed,
            unload=self._unload_model,
            is_loaded=self._model_loaded,
            refusal_for=self._push_refusal,
            llama=self._llama_adapter,
        )
        # Owner-use rule (spec worker-ollama-runtime-tuning, Requirements 9 to 12). The clock is injectable for tests.
        self._clock = time.monotonic
        self._wall_clock = lambda: datetime.now(timezone.utc)  # only estimates the Pause_Deadline: the Gateway sets it
        self._activity: Optional[ActivityState] = None
        self._last_swap: Optional[float] = None
        self._owner_use = False  # a Foreign_Model is loaded: capacity 0, jobs refused with worker_busy
        self._swapping = False
        self._unreadable = False
        self._owner_status: Optional[dict[str, Any]] = None  # the ``owner_use`` field of status.json
        # One adapter of each runtime for the whole life of the agent, so the processes survive a reconnection.
        self._vllm_adapter = VllmRuntime(settings.vllm_url, settings.vllm_api_key or None)
        self._vllm = VllmProcesses(self._vllm_adapter, settings.vllm_command, settings.vllm_start_timeout)
        self._ollama = build_ollama(settings)
        llama_root = state.state_dir() / "llamacpp"
        fetcher = ModelFetcher(  # the Worker downloads GGUF files itself; the token (gated repositories) is never logged
            llama_root / "models", token=lambda: (os.environ.get("PLEIADES_HF_TOKEN") or "").strip() or settings.hf_token or None,
            disk_floor_bytes=DEFAULT_DISK_FLOOR_BYTES,
        )
        self._llamacpp = LlamaCppAdapter(llama_root, on_failure=self._runtime_failed, fetcher=fetcher)
        wanted = {"ollama": [self._ollama], "vllm": [self._vllm_adapter]}.get(settings.runtime)
        self._manager = RuntimeManager(wanted if wanted is not None else [self._ollama, self._vllm_adapter, self._llamacpp])
        # Safety state of the free video memory (Requirement 5.8) and the ``safety_event`` messages waiting to be sent.
        self._safety_settings = settings.safety
        self._safety = SafetyMachine(self._safety_config(settings.safety))
        self._free_vram_gb: Optional[float] = None
        self._events: list[dict[str, Any]] = []
        self._no_gpu = False  # no NVIDIA GPU the Worker can read: it connects and serves nothing (Requirement 4.3)

    # -- public ------------------------------------------------------------------------
    async def run(self) -> None:
        """Connect and serve until ``stop`` is set. Reconnects with backoff after any failure."""
        backoff = MIN_BACKOFF
        state.discard_invalid_pause()  # an unlimited pause of an earlier build has no deadline: the Gateway state decides
        self._updater.startup()  # markers of an earlier update: confirmed or reported after the first ``policy``
        from .local_api import start_local_api  # late: local_api reads the agent's state

        local_api = await start_local_api(self)  # pipe or Unix socket for the owner; never a TCP port
        try:
            while not self.stop.is_set():
                started = time.monotonic()
                try:
                    await self._session()
                except FatalError:
                    self._status(False)
                    raise
                except (OSError, ConnectionClosed, websockets.WebSocketException, asyncio.TimeoutError) as exc:
                    self._last_error = type(exc).__name__
                    cert = certificate_error(exc)
                    if cert is not None:
                        self._tls_failures += 1
                        self._last_error = "certificate_not_verified"
                        logger.warning(
                            "server certificate not verified (%s); the token was not sent (failure %d)",
                            getattr(cert, "verify_message", None) or type(cert).__name__,
                            self._tls_failures,
                        )
                    else:
                        self._tls_failures = 0
                        logger.warning("connection lost (%s)", type(exc).__name__)
                finally:
                    await self._cancel_benchmark()
                    await self._model_ops.stop()  # the partial download stays in Ollama for the Gateway's retry
                    await self._cancel_allocation()
                    await self._cancel_jobs()
                    self._connected_since = None
                    self._status(False)
                if self.stop.is_set():
                    break
                backoff = MIN_BACKOFF if time.monotonic() - started > 60 else min(MAX_BACKOFF, backoff * 2)
                delay = backoff * random.uniform(0.5, 1.0)
                if self._tls_failures >= tls_failure_limit():
                    delay = TLS_FAILURE_WAIT_SECONDS
                    logger.error(
                        "%d consecutive certificate failures; check the Trust_Bundle in the state folder. Next attempt in %d minutes",
                        self._tls_failures,
                        int(delay // 60),
                    )
                logger.info("reconnecting in %.1f s", delay)
                try:
                    await asyncio.wait_for(self.stop.wait(), delay)
                except asyncio.TimeoutError:
                    pass
        finally:
            if local_api is not None:
                await local_api.close()
            await self._vllm.stop_all()  # processes this agent started leave with it
            await self._llamacpp.stop()  # and so do the Llama_Servers

    # -- one connection ----------------------------------------------------------------
    async def _session(self) -> None:
        settings = self.settings
        registry = await asyncio.to_thread(build_registry, settings, self._vllm_adapter, self._ollama)
        self._registry = registry
        await self._manager.discover()
        security = await asyncio.to_thread(security_reports, settings, registry)
        security["runtimes"].update(self._managed_security())
        self._security = security
        await self._read_gpu()
        models = await self._announce()
        if not self._manager.active():
            logger.warning("no local runtime answered; connecting with no models")
        if self._no_gpu:
            logger.warning("no NVIDIA GPU can be read; connecting without serving any model")
        hello: dict[str, Any] = {
            "type": "hello",
            "version": VERSION,
            "capabilities": list(CAPABILITIES),
            "runtimes": self._manager.hello_runtimes(),
            "models": models,
            "security": security,
            "mode": settings.mode,
            "hardware": await self._hardware(),
        }
        installed = self._installed_inventory(registry)
        if installed is not None:
            hello["installed"] = installed  # the Installed_Inventory: what Ollama holds, not only what is allocated
        if self.worker_id:
            hello["worker_id"] = self.worker_id
        next_token = state.load_next_token()  # a rotation in progress: the new token is used from this connection on
        try:
            ws = await websockets.connect(
                self.url,
                additional_headers={"Authorization": f"Bearer {next_token or self._token}"},
                open_timeout=15,
                ssl=context_for(self.url),  # verified TLS handshake first; the token header goes out after it
                max_size=8 * 1024 * 1024,
                proxy=server_proxy_url(self.url),  # the corporate proxy carries only this connection
            )
        except InvalidStatus as exc:
            if exc.response.status_code in (401, 403):
                if next_token:  # the rotation did not take: drop the new token and try the current one
                    state.clear_next_token()
                    raise OSError("the server refused the next worker token") from None
                raise FatalError("the server refused the worker token (revoked or invalid)") from None
            raise
        async with ws:
            await ws.send(json.dumps(hello))
            if next_token:  # connected with the new token: it is the current one now
                await asyncio.to_thread(state.promote_next_token)
                self._token = next_token
            self._connected_since = time.time()
            self._tls_failures = 0
            self._last_capacity = None
            self._activity = None  # a new connection starts the idle clock again
            logger.info("connected with %d models", len(models))
            self._status(True)
            self._updater.new_session()
            background = [
                asyncio.create_task(self._heartbeats(ws)),
                asyncio.create_task(self._control(ws)),
                asyncio.create_task(self._owner_use_loop()),
                asyncio.create_task(self._safety_loop(ws)),
                asyncio.create_task(self._supervise_loop()),
                asyncio.create_task(self._updater.run(ws)),
            ]
            try:
                await self._receive(ws)
            finally:
                for task in background:
                    task.cancel()
                await asyncio.gather(*background, return_exceptions=True)
            if ws.close_code == CLOSE_REPLACED:
                raise FatalError("another process connected with the same token")

    async def _receive(self, ws) -> None:
        receiver = asyncio.ensure_future(self._receive_loop(ws))
        stopper = asyncio.ensure_future(self.stop.wait())
        done, pending = await asyncio.wait({receiver, stopper}, return_when=asyncio.FIRST_COMPLETED)
        for task in pending:
            task.cancel()
        if receiver in done:
            receiver.result()
        else:
            await ws.close()

    async def _receive_loop(self, ws) -> None:
        async for raw in ws:
            try:
                message = json.loads(raw)
            except ValueError:
                continue
            if not isinstance(message, dict):
                continue
            kind = message.get("type")
            if kind == "assign":
                await self._assign(ws, message)
            elif kind == "cancel":
                await self._cancel(str(message.get("job_id")))
            elif kind == "preempt":
                job_id = str(message.get("job_id"))
                seq = self._seq.get(job_id, -1)
                if await self._cancel(job_id):
                    await self._send(ws, {"type": "preempted", "job_id": job_id, "seq": seq})
            elif kind == "benchmark":
                if self._benchmark_task is None or self._benchmark_task.done():
                    self._benchmark_task = asyncio.create_task(self._benchmark(ws, message))
            elif kind == "allocation":
                await self._cancel_allocation()  # the newest allocation replaces the one in progress
                self._allocation_task = asyncio.create_task(self._apply_allocation(ws, message))
            elif kind == "model_fit":
                self._model_fit = message
            elif kind == "pause_state":
                self._apply_pause_state(message)
            elif kind == "policy":
                self.policy = {m["model"]: m for m in message.get("models", []) if isinstance(m, dict) and "model" in m}
                mirror = message.get("registry_mirror")
                self.registry_mirror = mirror if valid_mirror(mirror) else None  # a host name, never a credential
                self.auto_update_enabled = message.get("auto_update_enabled") is not False
                self._apply_safety_policy(message.get("safety"))
                await self._updater.on_policy(ws, message)
            elif kind == "model_push":
                if self._draining:  # an update is about to start: the Gateway may try again later
                    await self._model_ops.refuse_push(ws, message, "worker_updating")
                else:
                    await self._model_ops.start_push(ws, message)
            elif kind == "model_push_cancel":
                await self._model_ops.cancel_push(message)
            elif kind == "model_remove":
                await self._model_ops.start_remove(ws, message)
            elif kind == "token_rotate":
                await self._token_rotate(message)

    async def _token_rotate(self, message: dict[str, Any]) -> None:
        """Store the token of a rotation as the next one. It is never logged; the next connection uses it."""
        token = message.get("token")
        if not isinstance(token, str) or not token.startswith(state.TOKEN_PREFIX) or token == self._token:
            logger.warning("token_rotate ignored: not a valid token")
            return
        try:
            await asyncio.to_thread(state.save_next_token, token)
        except OSError:
            logger.warning("token_rotate: the new token could not be stored")
            return
        logger.info("a new worker token was stored; it is used from the next connection")
    def _pause_active(self) -> bool:
        return pause_active(state.load_pause(), self._wall_clock())

    def _apply_pause_state(self, message: dict[str, Any]) -> None:
        """The Gateway state replaces the stored one, in both directions: a pause is stored, an end removes it."""
        if message.get("paused") is not True:
            state.clear_pause()
        else:
            record = record_from_gateway(
                str(message.get("paused_until") or ""), message.get("duration_seconds"),
                str(message.get("server_time") or ""), self._wall_clock(),
            )  # fmt: skip
            if record is None:
                logger.warning("a pause_state message without a valid deadline was ignored")
                return
            state.store_pause(record)
        self._last_capacity = None  # tell the Gateway the new capacity on the next control tick

    async def _heartbeats(self, ws) -> None:
        while True:
            await asyncio.sleep(HEARTBEAT_SECONDS)
            security = await asyncio.to_thread(security_reports, self.settings, self._registry) if self._registry else None
            if security is not None:
                security["runtimes"].update(self._managed_security())  # the hello lists them; a beat must not drop them
            beat: dict[str, Any] = {"type": "heartbeat", "load": len(self._jobs) / self._capacity()}
            loaded = await self._ollama_loaded()
            if loaded is not None:
                beat["loaded"] = loaded
            if self._free_vram_gb is not None:
                beat["safety"] = {"state": self._safety.state, "free_vram_gb": round(self._free_vram_gb, 2)}
            if security is not None:
                beat["security"] = security
                self._security = security
            if self._hardware_dirty:  # the disk changed (push or removal): the Gateway sizes the next push against it
                self._hardware_dirty = False
                beat["hardware"] = await self._hardware()
            await self._send(ws, beat)
            await self._refresh_models(ws)
            self._status(True)

    async def _refresh_models(self, ws) -> None:
        """Ask the runtime again and re-announce when its model list changed.

        Models pulled or removed by hand (`ollama pull` / `ollama rm`) reach the server within one
        heartbeat, so the server never routes to a model that is gone.
        """
        registry = self._registry
        if registry is None:
            return
        await asyncio.to_thread(registry.refresh)
        await self._manager.discover()
        previous = set(self._announced)
        current = {m["name"] for m in await self._announce()}
        if current != previous:
            await self._send_models(ws)

    async def _control(self, ws) -> None:
        """Send ``ready`` whenever the pause flag or the free capacity changes.

        ``capacity`` is the number of free slots. ``paused`` tells the server apart a paused worker from a busy one
        (every slot in use), which stays online and keeps its models listed. A worker in the ``degraded`` or ``cooldown``
        safety state reports capacity 0 and ``paused`` false, so the server reads it as busy.
        """
        while True:
            paused = self._pause_active() or self._measuring()
            # Owner use, a swap and a safety state report capacity 0 with ``paused`` false: the server reads "busy", not "paused".
            capacity = ready_capacity(
                paused,
                self._owner_use,
                self._swapping or self._draining or not self._safety.accepts_jobs or self._no_gpu,
                self._capacity(),
                len(self._jobs),
            )
            if (capacity, paused) != self._last_capacity:
                self._last_capacity = (capacity, paused)
                await self._send(ws, {"type": "ready", "capacity": capacity, "paused": paused})
                self._status(True)
            await self._flush_events(ws)
            await asyncio.sleep(CONTROL_POLL_SECONDS)

    # -- announcement, GPU and safety ---------------------------------------------------
    async def _announce(self) -> list[dict[str, Any]]:
        """The models to announce now: none without a readable GPU, else the registry's plus those of managed runtimes."""
        registry = self._registry
        if registry is None or self._no_gpu:
            self._announced = {}
            return []
        models = announce(self.settings, registry, self._security, self._allocation)
        seen = {m["name"] for m in models}
        listed = {a.name for a in registry.active_runtimes()}
        for adapter in self._manager.active():
            if adapter.name in listed or not adapter.managed:
                continue
            if self.settings.mode == "strict" and not self._security["runtimes"].get(adapter.name, {}).get("ok", False):
                continue
            try:
                entries = await adapter.catalog()
            except Exception:  # noqa: BLE001
                continue
            for entry in entries:
                name = entry.name
                if name in seen or not announceable(name) or (self.settings.models and name not in self.settings.models):
                    continue
                allocated = self._allocation is not None and _allocated(name, self._allocation)
                if not entry.loaded and not (entry.installed and allocated):
                    continue  # an allocated model on disk is announced before its first load
                if self._allocation is not None and not allocated:
                    continue
                seen.add(name)
                item: dict[str, Any] = {"name": name, "runtime": adapter.name, "loaded": entry.loaded, "max_concurrency": self.settings.limit_for(name)}
                if entry.size_bytes > 0:
                    item["size_bytes"] = entry.size_bytes
                planned = self._llama_contexts.get(name)
                if planned is not None and adapter.name == self._llamacpp.name:
                    item["context_loaded"] = planned[0]  # tokens a request may use: the plan's context per slot
                    if planned[1]:
                        item["context_window"] = planned[1]
                models.append(item)
        self._announced = {m["name"]: m["runtime"] for m in models}
        return models

    def _managed_security(self) -> dict[str, dict[str, Any]]:
        """A managed runtime listens on loopback with a random key only this worker knows, so it reports as safe."""
        return {a.name: {"ok": True, "issues": []} for a in self._manager.active() if a.managed}

    async def _read_gpu(self) -> bool:
        """Read the GPU and set ``_no_gpu`` (Requirement 4.3). Returns whether the serving decision changed."""
        gpu = await asyncio.to_thread(gpu_memory_gb)
        serve = serving_decision(gpu is not None).serve
        self._free_vram_gb = None if gpu is None else gpu[1]
        changed = self._no_gpu == serve
        self._no_gpu = not serve
        if changed:
            self._last_capacity = None
            if self._no_gpu:
                self._emit(serving_decision(False).reason or "no_gpu")
        return changed

    @staticmethod
    def _safety_config(values: SafetySettings) -> SafetyConfig:
        return SafetyConfig(
            values.safety_free_bytes,
            values.recovery_free_bytes,
            values.recovery_readings,
            values.thermal_limit_c,
            values.thermal_resume_margin_c,
        )

    def _apply_safety_policy(self, policy: Any) -> None:
        """Apply ``policy.safety`` over the local settings (the Gateway value wins). Never raises."""
        try:
            self._read_context_limits(policy)
            values = self.settings.safety.with_policy(policy)
            if values == self._safety_settings:
                return
            self._safety_settings = values
            machine = self._safety
            self._safety = SafetyMachine(self._safety_config(values), machine.state, machine.good_readings, machine.cause)
            logger.info("safety settings updated from the Gateway policy")
        except Exception:  # noqa: BLE001 - a bad policy must not stop the worker
            logger.exception("could not apply policy.safety: the current safety settings stay")

    async def _safety_loop(self, ws) -> None:
        while True:
            try:
                await self._safety_poll(ws)
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001 - this rule must never stop the worker
                logger.exception("safety poll failed")
            await asyncio.sleep(self._safety_settings.poll_seconds)

    async def _safety_poll(self, ws) -> None:
        """One reading of the free video memory: move the safety state machine and announce a change (Requirement 5.8)."""
        if await self._read_gpu():
            await self._send_models(ws)
        free = self._free_vram_gb
        if free is None:
            return
        snapshot = await self._snapshot()
        holds_model = bool(snapshot) and any(memory for _, memory in snapshot)
        if snapshot:
            await self._unload_offloaded(snapshot)
        temperature = await asyncio.to_thread(gpu_temperature_c)
        limit = self._safety.config.thermal_limit_c
        hot = temperature is not None and limit is not None and temperature > limit
        if holds_model or self._safety.state != "ok" or hot:
            # Without a model the free video memory is not judged (the Owner may be using it); only heat degrades.
            judged = holds_model or self._safety.state != "ok"
            free_bytes = int(free * _GIB) if judged else max(int(free * _GIB), self._safety.config.recovery_free_bytes)
            following = self._safety.observe(free_bytes, temperature)
            if following.state != self._safety.state:
                kind = "thermal" if "thermal" in (following.cause, self._safety.cause) else "vram"
                logger.info("%s safety state: %s -> %s", kind, self._safety.state, following.state)
                detail: dict[str, Any] = {"free_vram_gb": round(free, 2)}
                if temperature is not None:
                    detail["temperature_c"] = round(temperature, 1)
                self._emit(f"{kind}_{following.state}", detail=detail)
                self._last_capacity = None
            self._safety = following
        await self._flush_events(ws)

    async def _supervise_loop(self) -> None:
        """Restart a Llama_Server that exited, with the adapter's back-off."""
        while True:
            await asyncio.sleep(LLAMACPP_SUPERVISE_SECONDS)
            if self._manager.adapter(self._llamacpp.name) is None:
                continue
            try:
                if await self._llamacpp.supervise():
                    self._last_capacity = None
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001
                logger.exception("llama.cpp supervision failed")

    def _runtime_failed(self, model: str, reason: str) -> None:
        """A Llama_Server exited or was given up (called by the adapter): tell the Gateway with a ``safety_event``."""
        self._emit(reason, model, {"runtime": self._llamacpp.name})

    def _emit(self, kind: str, model: Optional[str] = None, detail: Optional[dict[str, Any]] = None) -> None:
        """Queue a ``safety_event`` for the Gateway. It holds a kind, a model name and numbers, never prompt text."""
        event: dict[str, Any] = {"type": "safety_event", "kind": kind}
        if model:
            event["model"] = model[:MAX_EVENT_MODEL]
        if detail:
            event["detail"] = detail
        self._events.append(event)
        del self._events[:-MAX_SAFETY_EVENTS]

    async def _flush_events(self, ws) -> None:
        while self._events:
            await self._send(ws, self._events.pop(0))

    # -- jobs --------------------------------------------------------------------------
    async def _assign(self, ws, message: dict[str, Any]) -> None:
        job_id = str(message.get("job_id") or "")
        if not job_id:
            return
        model = str(message.get("model") or "")
        if not self.policy:
            await self._send(ws, _error(job_id, "no_policy", "The worker has no model policy yet.", True))
            return
        if self._pause_active():  # second line behind the Gateway, which dispatches nothing to a paused worker
            await self._send(ws, _error(job_id, "worker_paused", "The worker is paused.", True))
            return
        runtime_name = self._announced.get(model)
        entry = self.policy.get(model)
        if runtime_name is None or entry is None or entry.get("state") != "available":
            await self._send(ws, _error(job_id, "model_not_available", "The model is not available on this worker.", False))
            return
        running = sum(1 for m in self._job_model.values() if m == model)
        if self._model_ops.removing(model):  # being deleted right now
            await self._send(ws, _error(job_id, "worker_busy", "The model is being removed.", True))
            return
        if self._owner_use or self._swapping or self._draining:  # a race with ``ready``: refuse before touching Ollama
            await self._send(ws, _error(job_id, "worker_busy", "The worker is not available right now.", True))
            return
        if self._measuring() or len(self._jobs) >= self._capacity() or running >= self.settings.limit_for(model):
            await self._send(ws, _error(job_id, "worker_busy", "The worker has no free slot.", True))
            return
        adapter = self._adapter_for(model)
        if adapter is None or adapter.name != runtime_name or not hasattr(adapter, "stream_chat"):
            await self._send(ws, _error(job_id, "runtime_unavailable", "The runtime is not available.", True))
            return
        params = dict(message.get("params") or {})
        cap = entry.get("max_output_tokens")
        if isinstance(cap, int) and cap > 0:
            params["max_tokens"] = min(int(params.get("max_tokens") or cap), cap)
        timeout = float(entry.get("timeout_seconds") or self.settings.timeout_seconds)
        prefix, first_seq = _resume_of(message.get("resume"))
        if prefix and isinstance(params.get("max_tokens"), int):
            done = int((message.get("resume") or {}).get("chunks") or 0)
            params["max_tokens"] = max(1, params["max_tokens"] - done)
        self._seq[job_id] = first_seq - 1
        self._job_model[job_id] = model
        self._jobs[job_id] = asyncio.create_task(
            self._generate(ws, adapter, job_id, model, message.get("messages") or [], params, timeout, prefix, first_seq)
        )
        self._last_capacity = None  # tell the server the new free capacity on the next control tick

    async def _generate(
        self, ws, adapter, job_id: str, model: str, messages: list, params: dict, timeout: float, prefix: str = "", first_seq: int = 0
    ) -> None:
        seq = first_seq
        stream = None
        try:
            if _can(adapter, VRAM_REPORT):  # the runtime reports video memory: GPU-only placement is checked (Requirement 4)
                refusal, was_loaded = await self._prepare_load(adapter, job_id, model, timeout)
                if refusal is None and not was_loaded:  # a new load: all the weights must sit in VRAM before the job runs
                    refusal = await self._load_checked(adapter, job_id, model)
                if refusal is not None:
                    await self._send(ws, refusal)
                    return
            request: dict[str, Any] = {"model": model, "messages": messages, "params": params, "timeout": timeout}
            if prefix:
                request["prefix"] = prefix
            stream = adapter.stream_chat(request)
            finish: Optional[str] = None
            usage: Optional[dict] = None
            async for chunk in stream:
                if chunk.content or chunk.reasoning or chunk.tool_calls:
                    message: dict[str, Any] = {"type": "chunk", "job_id": job_id, "seq": seq}
                    if chunk.content:
                        message["delta"] = chunk.content
                    if chunk.reasoning:
                        message["reasoning"] = chunk.reasoning  # the contract name; the Gateway also reads ``reasoning_delta``
                    if chunk.tool_calls:
                        message["tool_calls"] = chunk.tool_calls
                    await self._send(ws, message)
                    self._seq[job_id] = seq
                    seq += 1
                if chunk.usage:
                    usage = chunk.usage  # a runtime may send the usage after the chunk that carries ``finish_reason``
                if chunk.finish_reason is not None:
                    finish = chunk.finish_reason
            if finish is not None:
                await self._send(ws, {"type": "done", "job_id": job_id, "finish_reason": finish, "usage": usage or {}})
                return
            await self._send(ws, _error(job_id, "runtime_invalid_response", "The runtime ended the stream early.", True))
        except asyncio.CancelledError:
            raise
        except RuntimeStreamError as exc:
            await self._send(ws, _error(job_id, exc.code, "The runtime failed.", exc.retryable))
        except ConnectionClosed:
            pass
        except Exception:  # noqa: BLE001 - one job must not stop the worker
            logger.exception("job failed")
            await self._send(ws, _error(job_id, "worker_error", "The worker failed to run the job.", True))
        finally:
            if stream is not None:
                try:
                    await stream.aclose()
                except Exception:  # noqa: BLE001
                    pass
            self._jobs.pop(job_id, None)
            self._seq.pop(job_id, None)
            self._job_model.pop(job_id, None)
            self._last_capacity = None

    # -- GPU-only execution (Ollama) ----------------------------------------------------
    async def _ollama_loaded(self) -> Optional[list[dict[str, Any]]]:
        """Models in runtime memory (``name``, ``size``, ``size_vram`` in bytes), or ``None`` when no runtime reports them."""
        snapshot = await self._snapshot()
        if snapshot is None:
            return None
        return [
            {"name": name, "size": m.vram_bytes + m.offloaded_bytes, "size_vram": m.vram_bytes}
            for _, memory in snapshot
            for name, m in memory.items()
        ]

    def _reporting_adapters(self) -> list:
        """The active adapters that report video memory per model, each once, whichever way they were discovered."""
        found: dict[str, Any] = {}
        for adapter in [*(self._registry.active_runtimes() if self._registry else []), *self._manager.active()]:
            if _can(adapter, VRAM_REPORT):
                found.setdefault(adapter.name, adapter)
        return list(found.values())

    async def _snapshot(self) -> Optional[list[tuple[Any, dict[str, ModelMemory]]]]:
        """``(adapter, memory())`` of each reporting adapter. ``None`` when there is none or one of them fails."""
        adapters = self._reporting_adapters()
        if not adapters:
            return None
        result = []
        for adapter in adapters:
            try:
                result.append((adapter, await adapter.memory()))
            except Exception:  # noqa: BLE001
                return None
        return result

    async def _unload_offloaded(self, snapshot: list[tuple[Any, dict[str, ModelMemory]]]) -> None:
        """Unload each model a runtime reports as partly outside video memory and report it (Requirement 4.2)."""
        for adapter, memory in snapshot:
            for name, m in memory.items():
                size = m.vram_bytes + m.offloaded_bytes
                if not loaded_model_action(self._allocation is None or name in self._allocation, size, m.vram_bytes).unavailable_reason:
                    continue
                try:
                    await adapter.unload(name)
                except Exception:  # noqa: BLE001 - a model the Owner loaded stays: the runtime refuses to unload it
                    continue
                logger.warning("model %s is not entirely in GPU memory; it was unloaded", name)
                self._emit(OFFLOADED_REASON, name, {"runtime": adapter.name, "offloaded_bytes": m.offloaded_bytes})

    def _disk_figures(self, ollama_free: Optional[int]) -> dict[str, int]:
        """Free bytes of the volume each runtime stores its models on (llama.cpp has its own folder)."""
        figures: dict[str, int] = {}
        if ollama_free is not None:
            figures["ollama"] = ollama_free
        llama = disk_free_bytes(self._llamacpp.models_dir)
        if llama is not None:
            figures["llamacpp"] = llama
        return figures
    def _disk_figures(self, ollama_free: Optional[int]) -> dict[str, int]:
        """Free bytes of the volume each runtime stores its models on (llama.cpp has its own folder)."""
        figures: dict[str, int] = {}
        if ollama_free is not None:
            figures["ollama"] = ollama_free
        llama = disk_free_bytes(self._llamacpp.models_dir)
        if llama is not None:
            figures["llamacpp"] = llama
        return figures
    async def _hardware(self) -> dict[str, Any]:
        """Hardware report whose free VRAM adds back the VRAM held by Resident_Models (allocated models only)."""
        hardware = await asyncio.to_thread(collect_hardware)
        hardware["disk_free_by_runtime"] = await asyncio.to_thread(self._disk_figures, hardware.get("disk_free_bytes"))
        loaded = await self._ollama_loaded()
        allocation = self._allocation
        resident = sum(
            m.get("size_vram", 0) / _GIB for m in loaded or [] if allocation is None or _allocated(m["name"], allocation)
        )
        if resident > 0:
            for gpu in hardware.get("gpus", []):
                total = float(gpu["vram_total_gb"])
                free = float(gpu["vram_free_gb"])
                share = min(resident, max(0.0, total - free))  # a GPU cannot hold more than it has used
                gpu["vram_free_gb"] = round(reported_free_gb(free, total, share), 2)
                resident -= share
        return hardware

    def _fit_entry(self, model: str) -> tuple[Optional[float], Optional[float]]:
        """``(required_gb, usable_gb)`` from the latest ``model_fit``; ``None`` when the gateway did not send them."""
        fit = self._model_fit
        usable = fit.get("usable_gb")
        for item in fit.get("models") or []:
            if isinstance(item, dict) and item.get("model") == model:
                required = item.get("required_gb")
                return (
                    float(required) if isinstance(required, (int, float)) else None,
                    float(usable) if isinstance(usable, (int, float)) else None,
                )
        return None, float(usable) if isinstance(usable, (int, float)) else None

    async def _prepare_load(self, adapter, job_id: str, model: str, timeout: float) -> tuple[Optional[dict[str, Any]], bool]:
        """Unload idle models so ``model`` fits in VRAM. Returns ``(error message or None, model already loaded)``.

        The budget and the fit come from ``vram_planner``; ``plan_load`` only picks which idle models go first. A model
        that does not fit even alone fails with ``insufficient_vram``. Fails closed: when the memory report fails the job
        is refused with a retryable error and never runs.
        """
        required, usable = self._fit_entry(model)
        deadline = time.monotonic() + timeout
        while True:
            async with self._load_lock:
                try:
                    memory = await adapter.memory()
                except Exception:  # noqa: BLE001
                    logger.warning("the runtime memory report failed; the job is refused")
                    return _error(job_id, "runtime_unavailable", "The runtime memory state is unknown.", True), False
                was_loaded = model in memory
                if required is None or usable is None:
                    return None, was_loaded  # no figures from the gateway: nothing to plan
                need = int(required * _GIB)
                if not was_loaded and need > int(usable * _GIB):  # it does not fit even alone
                    logger.warning("model %s needs more video memory than this worker may use", model)
                    self._emit(INSUFFICIENT_VRAM, model, {"required_gb": round(required, 2), "usable_gb": round(usable, 2)})
                    return _error(job_id, INSUFFICIENT_VRAM, "The model does not fit in the video memory of this worker.", False), False
                busy = {m for j, m in self._job_model.items() if j != job_id}
                busy |= set(self._foreign_in(list(memory)))  # protected: never unloaded for a job
                sizes = {name: m.vram_bytes + m.offloaded_bytes for name, m in memory.items()}
                loaded_vram = sum(m.vram_bytes for m in memory.values())
                gpu = await asyncio.to_thread(gpu_memory_gb)
                budget_gb = usable if gpu is None else effective_usable_gb(usable, gpu[1], loaded_vram / _GIB)
                if fits(int(budget_gb * _GIB), [s for name, s in sizes.items() if name != model], need):
                    return None, was_loaded
                plan = plan_load(model, {name: s / _GIB for name, s in sizes.items()}, busy, required, budget_gb)
                if not plan.wait:
                    try:
                        for name in plan.unload:
                            await adapter.unload(name)
                    except PermissionError:
                        plan = None  # a model the Owner holds stands in the way: wait like for a busy one
                    except Exception:  # noqa: BLE001
                        logger.warning("a model could not be unloaded; the job is refused")
                        return _error(job_id, "runtime_unavailable", "A model could not be unloaded.", True), False
                    if plan is not None:
                        return None, was_loaded
            if time.monotonic() >= deadline:
                return _error(job_id, "worker_busy", "The GPU is held by busy models.", True), False
            await asyncio.sleep(CONTROL_POLL_SECONDS)  # a busy model has to end first

    async def _load_checked(self, adapter, job_id: str, model: str) -> Optional[dict[str, Any]]:
        """Load ``model`` through the adapter and check it sits entirely in VRAM. Returns an error message or ``None``."""
        try:
            await adapter.load(model, None)
        except RuntimeStreamError as exc:
            return _error(job_id, exc.code, "The runtime could not load the model.", exc.retryable)
        except Exception:  # noqa: BLE001
            logger.warning("the runtime could not load model %s", model)
            return _error(job_id, "runtime_unavailable", "The runtime could not load the model.", True)
        return await self._check_residency(adapter, job_id, model)

    async def _check_residency(self, adapter, job_id: str, model: str) -> Optional[dict[str, Any]]:
        """After a new load: unload and fail with ``model_offloaded`` when any part sits outside VRAM. Fails closed."""
        try:
            memory = await adapter.memory()
        except Exception:  # noqa: BLE001
            logger.warning("the runtime memory report failed after the load; the job is refused")
            return _error(job_id, "runtime_unavailable", "The runtime memory state is unknown.", True)
        item = memory.get(model)
        if item is None:
            return _error(job_id, "runtime_unavailable", "The model is not in memory.", True)
        size = item.vram_bytes + item.offloaded_bytes
        if fits_fully_in_vram(size, item.vram_bytes) and not loaded_model_action(True, size, item.vram_bytes).unload:
            return None
        logger.warning("model %s is not entirely in GPU memory; unloading it", model)
        try:
            await adapter.unload(model)
        except Exception:  # noqa: BLE001
            logger.warning("the runtime could not unload an offloaded model")
        self._emit(OFFLOADED_REASON, model, {"runtime": adapter.name, "offloaded_bytes": item.offloaded_bytes})
        return _error(job_id, "model_offloaded", "The model did not fit entirely in GPU memory.", True)

    # -- Owner use (Ollama) -------------------------------------------------------------
    def _foreign_in(self, names: list[str]) -> tuple[str, ...]:
        """The loaded models that are not in the allocation. Empty when the worker is not managed."""
        allocation = self._allocation
        if allocation is None:
            return ()
        return foreign_models(names, {n for n in names if _allocated(n, allocation)})

    def _ollama_adapter(self):
        """The detected runtime that shows what the Owner keeps loaded (it exposes ``ps`` with the keep-alive), if any."""
        adapters = [*(self._registry.active_runtimes() if self._registry else []), *self._manager.active()]
        return next((a for a in adapters if not getattr(a, "managed", True) and callable(getattr(a, "ps", None))), None)

    async def _owner_use_loop(self) -> None:
        """Poll Ollama and the GPU every ``POLL_SECONDS`` and run the Swap when the Owner has been idle long enough."""
        while True:
            try:
                await self._owner_poll()
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001 - this rule must never stop the worker
                logger.exception("owner-use poll failed")
            await asyncio.sleep(POLL_SECONDS)

    async def _owner_poll(self) -> None:
        """One poll: observe, update the activity time, set the Owner-use flag, decide, and apply a Swap."""
        adapter = self._ollama_adapter()
        if adapter is None or self._allocation is None:
            self._set_owner_use(False, (), 0.0)
            return
        now = self._clock()
        if self._activity is None:
            self._activity = ActivityState(last_activity=now)
        try:
            raw = await asyncio.to_thread(adapter.ps)
        except Exception:  # noqa: BLE001
            raw = None
        loaded: Optional[dict[str, LoadedInfo]] = None
        if raw is not None:
            loaded = {
                m["name"]: LoadedInfo(m.get("size", 0) / _GIB, m.get("size_vram", 0) / _GIB, str(m.get("expires_at") or ""))
                for m in raw
            }
        utilization = await asyncio.to_thread(gpu_utilization)
        busy_now = bool(self._jobs) or self._swapping or self._load_lock.locked()
        unreadable = raw is None or utilization is None
        if unreadable and not self._unreadable and self._activity.last_foreign:
            logger.warning("Ollama or the GPU could not be read; the Owner counts as active")
        self._unreadable = unreadable
        names = list(loaded or ())
        # Ollama may list ``name:latest`` for an allocation written as ``name``.
        allocated = {n for n in names if _allocated(n, self._allocation)} | set(self._allocation)
        self._activity = update_activity(self._activity, Observation(loaded, utilization, busy_now), allocated, now)
        if loaded is None:
            return  # unreadable: keep the flags and decide nothing
        foreign = foreign_models(names, allocated)
        idle = now - self._activity.last_activity
        idle_limit = self.settings.owner_idle_seconds
        self._set_owner_use(bool(foreign), foreign, max(0.0, idle_limit - idle))
        if not self.settings.owner_unload:
            return  # the Owner's models are never unloaded unless the Owner opted in (Requirement 3.3)
        decision = decide_swap(
            names, allocated, set(self._job_model.values()), self._activity.restore_set, self._activity.last_activity,
            now, idle_limit, self._last_swap, MIN_SWAP_INTERVAL_SECONDS, self._pause_active(),
        )
        if decision.action is Action.UNLOAD_AND_RESTORE:
            await self._swap(adapter, decision)

    def _set_owner_use(self, active: bool, models: tuple[str, ...], idle_remaining: float) -> None:
        """Set the Owner-use flag and the ``owner_use`` field of status.json; write the file on a change of 10 s or more."""
        if active != self._owner_use:
            if active:
                logger.info("Ollama is in use by the Owner (%s)", ", ".join(models))
            else:
                logger.info("the Owner no longer holds a model in Ollama")
            self._last_capacity = None
        self._owner_use = active
        new = {"models": list(models), "idle_remaining_seconds": int(idle_remaining)} if active else None
        old = self._owner_status
        changed = (new is None) != (old is None) or (
            new is not None and old is not None
            and (new["models"] != old["models"] or abs(new["idle_remaining_seconds"] - old["idle_remaining_seconds"]) >= 10)
        )
        if changed:
            self._owner_status = new
            self._status(True)

    async def _swap(self, adapter, decision: SwapDecision) -> None:
        """Unload the Foreign_Models, then load the Restore_Set again. Failures log one warning and send nothing to the gateway."""
        async with self._load_lock:
            self._swapping = True
            self._last_capacity = None
            try:
                logger.info("the Owner has been idle; unloading %s and restoring %s", ", ".join(decision.unload), ", ".join(decision.restore) or "nothing")
                try:
                    for name in decision.unload:
                        await adapter.unload(name)  # the adapter refuses a model the Worker did not load unless the Owner opted in
                except Exception:  # noqa: BLE001
                    logger.warning("swap: a foreign model could not be unloaded")
                    return
                for model in decision.restore:
                    await self._restore(adapter, model)
            finally:
                self._swapping = False
                self._last_swap = self._clock()
                self._last_capacity = None

    async def _restore(self, adapter, model: str) -> None:
        """Load ``model`` through the planner and the GPU-only check, as a job would. Never raises."""
        try:
            required, usable = self._fit_entry(model)
            if required is not None and usable is not None:
                memory = await adapter.memory()
                gpu = await asyncio.to_thread(gpu_memory_gb)
                loaded_vram = sum(m.vram_bytes for m in memory.values())
                budget_gb = usable if gpu is None else effective_usable_gb(usable, gpu[1], loaded_vram / _GIB)
                sizes = {name: m.vram_bytes + m.offloaded_bytes for name, m in memory.items()}
                busy = {m for m in self._job_model.values()}
                plan = plan_load(model, {name: s / _GIB for name, s in sizes.items()}, busy, required, budget_gb)
                if plan.wait:
                    logger.warning("swap: model %s was not restored, the GPU is held by busy models", model)
                    return
                for name in plan.unload:
                    await adapter.unload(name)
            await adapter.load(model, None)
            failure = await self._check_residency(adapter, "", model)
            if failure is not None:
                logger.warning("swap: model %s was not restored (%s)", model, failure["code"])
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001
            logger.warning("swap: model %s could not be restored", model)

    async def _cancel(self, job_id: str) -> bool:
        task = self._jobs.pop(job_id, None)
        if task is None:
            return False
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        self._seq.pop(job_id, None)
        self._job_model.pop(job_id, None)
        self._last_capacity = None
        return True

    # -- model push and removal ---------------------------------------------------------
    def _installed_inventory(self, registry: RuntimeRegistry) -> Optional[list[dict[str, Any]]]:
        """The Installed_Inventory from the last listing of the runtime that installs models, or ``None`` when none answered."""
        adapter = next((a for a in registry.active_runtimes() if _can(a, INSTALL_CAPABILITY)), None)
        found: Optional[list[dict[str, Any]]] = None
        if adapter is not None:
            sizes: dict[str, int] = getattr(adapter, "model_sizes", {}) or {}
            remote = getattr(adapter, "cloud_models", None) or frozenset()
            names = registry.models_for(adapter.name)
            found = installed_inventory([{"name": n, "size": sizes.get(n), **({"remote_host": "cloud"} if n in remote else {})} for n in names])
        llama = self._llama_adapter()  # the GGUF models the Worker downloaded itself
        if llama is not None and hasattr(llama, "installed"):
            gguf = installed_inventory([{"name": n, "size": s} for n, s in llama.installed()])
            found = (found or []) + gguf
        return found

    def _update_blocked(self) -> bool:
        """An Active_Push, an allocation download or a measurement runs: an update waits for it."""
        allocating = self._allocation_task is not None and not self._allocation_task.done()
        return self._model_ops.pushing() is not None or allocating or self._measuring()

    def _set_draining(self, draining: bool) -> None:
        self._draining = draining
        self._last_capacity = None  # tell the Gateway on the next control tick

    def _model_in_use(self, model: str) -> bool:
        """A job uses ``model`` right now (the name may be written with or without ``:latest``)."""
        return any(find_installed(model, [m]) or find_installed(m, [model]) for m in self._job_model.values())

    def _in_allocation(self, model: str) -> bool:
        allocation = self._allocation
        if allocation is None:
            return False
        return _allocated(model, allocation) or find_installed(model, allocation) is not None

    async def _models_changed(self, ws) -> None:
        """A push or a removal ended: read the runtime again, announce the models and report the disk at the next heartbeat."""
        self._hardware_dirty = True
        if self._registry is not None:
            await asyncio.to_thread(self._registry.refresh)
            await self._send_models(ws)

    async def _unload_model(self, model: str) -> None:
        """Unload ``model`` before the Admin's removal deletes it. The Admin asked for this, so the adapter's own-model guard does not apply."""
        adapter = self._adapter_for(model)
        if adapter is not None:
            await asyncio.to_thread(adapter.unload, model)

    def _adapter_for(self, model: str):
        """The adapter that serves ``model``: the registry's, else the one the model was announced for."""
        adapter = self._registry.resolve(model) if self._registry else None
        if adapter is None and model in self._announced:
            adapter = self._manager.adapter(self._announced[model])
        return adapter

    def _llama_adapter(self):
        """The llama.cpp adapter when it is present on this machine and can install models, else ``None``."""
        adapter = self._manager.adapter(self._llamacpp.name)
        return adapter if adapter is not None and _can(adapter, INSTALL_CAPABILITY) else None

    def _read_context_limits(self, policy: Any) -> None:
        """The Gateway context ceiling and minimum context from ``policy.safety``. A bad value keeps the current one."""
        safety = policy if isinstance(policy, dict) else {}
        for key, attr in (("context_ceiling", "_context_ceiling"), ("min_context", "_min_context")):
            value = safety.get(key)
            if isinstance(value, int) and not isinstance(value, bool) and value >= 1:
                setattr(self, attr, value)

    def _push_refusal(self, model: str) -> Optional[str]:
        """``runtime_not_supported`` when no runtime found on this machine can install this kind of reference."""
        installable = {a.name for a in self._manager.active() if _can(a, INSTALL_CAPABILITY)}
        return push_refusal(model, installable)

    async def _model_loaded(self, model: str) -> bool:
        loaded = await self._ollama_loaded()
        return any(m["name"] == model for m in loaded or [])

    # -- allocation --------------------------------------------------------------------
    async def _apply_allocation(self, ws, message: dict[str, Any]) -> None:
        """Make the runtime serve the allocated models, then tell the server what is announced and what failed."""
        registry = self._registry
        if registry is None:
            return
        try:
            wanted: Optional[dict[str, dict[str, Any]]] = None
            named: dict[str, str] = {}
            artifacts: dict[str, Any] = {}
            llama_settings: dict[str, tuple[Any, Any]] = {}
            slots: dict[str, int] = {}
            if message.get("managed"):
                wanted = {}
                for item in message.get("models") or []:
                    if isinstance(item, dict) and isinstance(item.get("model"), str) and item["model"].strip():
                        args = item.get("vllm_args")
                        name = item["model"].strip()
                        wanted[name] = dict(args) if isinstance(args, dict) else {}
                        if isinstance(item.get("runtime"), str) and item["runtime"].strip():
                            named[name] = item["runtime"].strip()
                        if isinstance(item.get("artifact"), dict):
                            artifacts[name] = item["artifact"]
                        if "llamacpp_build" in item or "llamacpp_options" in item:
                            llama_settings[name] = (item.get("llamacpp_build"), item.get("llamacpp_options"))
                        count = item.get("max_concurrency")
                        if isinstance(count, int) and not isinstance(count, bool) and count >= 1:
                            slots[name] = count
            self._allocation_runtimes = named
            self._allocation_artifacts = artifacts
            self._allocation_llamacpp = llama_settings
            self._allocation_slots = slots
            self._allocation = None if wanted is None else set(wanted)
            for adapter in self._reporting_adapters():  # an allocated model that was already resident is the Worker's own
                adopt = getattr(adapter, "adopt", None)
                if adopt is not None:
                    adopt(self._allocation or ())
            await self._send_models(ws)  # what left the allocation is not announced from now on
            outcomes = []
            for model, args in (wanted or {}).items():
                outcomes.append(await self._ensure_model(model, args))
            await self._stop_unallocated()
            await asyncio.to_thread(registry.refresh)
            await self._send_models(ws)
            if wanted is not None:
                await self._send(ws, {"type": "allocation_result", "models": outcomes})
        except asyncio.CancelledError:
            raise
        except Exception:  # noqa: BLE001 - a failed allocation must not stop the worker
            logger.exception("allocation failed")

    async def _ensure_model(self, model: str, arguments: dict[str, Any]) -> dict[str, Any]:
        """Make ``model`` available on a local runtime. Returns the outcome in the wire format."""
        registry = self._registry
        assert registry is not None
        settings = self.settings
        try:
            await asyncio.to_thread(registry.refresh)
            chosen = self._runtime_for(model, arguments, llama_ok=reference_kind(model) != "ollama")
            if chosen == self._llamacpp.name:
                return await self._ensure_llama_model(model)
            if chosen == "ollama":
                await refuse_cloud_model(settings.ollama_url, model)  # before the resolve check: an installed cloud entry is not ready
            if registry.resolve(model) is None and registry.resolve(f"{model}:latest") is None:
                runtime = chosen
                if runtime is None:  # the named runtime cannot serve here, or none can
                    return {"model": model, "status": FAILED, "code": "runtime_not_available"}
                check_source(model, runtime, settings.model_sources)
                async with self._pull_lock:  # a Model_Push and an Allocation pull never download together
                    if runtime == "ollama":
                        await install_through_contract(self._ollama, model)  # Requirement 1.5: the runtime contract, not Ollama's API
                    elif runtime == "vllm":
                        await self._vllm.start(model, arguments)
                    else:
                        return {"model": model, "status": FAILED, "code": "runtime_not_available"}
                self._hardware_dirty = True
                await asyncio.to_thread(registry.refresh)
            if registry.resolve(model) is None and registry.resolve(f"{model}:latest") is None:
                return {"model": model, "status": FAILED, "code": "model_not_available"}
            return {"model": model, "status": READY}
        except AllocationRefusedError as exc:
            logger.warning("model %s refused: %s", model, exc.code)
            return {"model": model, "status": REFUSED, "code": exc.code}
        except FetchError as exc:
            logger.warning("model %s could not be downloaded: %s", model, exc.code)
            return {"model": model, "status": FAILED, "code": exc.code}
        except PlanError as exc:
            logger.warning("model %s does not fit the video memory: %s", model, exc.code)
            return {"model": model, "status": FAILED, "code": exc.code}
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            code = str(exc) if isinstance(exc, RuntimeError) and str(exc).startswith(("vllm_", "pull_")) else "allocation_failed"
            logger.warning("model %s could not be prepared: %s", model, code)
            return {"model": model, "status": FAILED, "code": code}

    async def _ensure_llama_model(self, model: str) -> dict[str, Any]:
        """A GGUF model for llama.cpp: check the source, let the adapter download and verify it, then build the load plan.

        The revision, hash and size come from the Gateway (``artifact`` of the allocation). llama.cpp's own download is not used.
        """
        adapter = self._llama_adapter()
        if adapter is None:
            return {"model": model, "status": FAILED, "code": "runtime_not_available"}
        check_source(model, adapter.name, self.settings.model_sources)
        artifact = self._allocation_artifacts.get(model)
        if artifact is None and not adapter.is_installed(model):
            return {"model": model, "status": FAILED, "code": "artifact_required"}
        if artifact is None or not adapter.is_installed(model, artifact):
            async with self._pull_lock:  # a Model_Push and an Allocation pull never download together
                await install_through_contract(adapter, model, artifact)
            self._hardware_dirty = True
        path = adapter.model_path(model, artifact)
        if path is None:
            return {"model": model, "status": FAILED, "code": "model_not_available"}
        build, options = self._allocation_llamacpp.get(model, (None, None))
        try:
            adapter.set_profile(model, build, options)  # the model starts with the binary of its build and its server defaults
            await adapter.ensure_build(build)  # a named build is installed on demand, hash-checked, side by side
        except (InvalidOptions, InstallError) as exc:
            logger.warning("model %s: llama.cpp build or options refused: %s", model, exc.code)
            return {"model": model, "status": FAILED, "code": exc.code}
        planned = await self._plan_llama(adapter, model, path)
        adapter.set_plan(model, planned.plan)
        window = None
        try:
            from runtimes.gguf_meta import read_gguf_file  # noqa: PLC0415

            window = await asyncio.to_thread(lambda: read_gguf_file(path).context_length)
        except Exception:  # noqa: BLE001 - the window is informative only
            window = None
        self._llama_contexts[model] = (planned.per_slot_context, window)
        return {"model": model, "status": READY}

    async def _plan_llama(self, adapter, model: str, path: str):
        """``LlamaLoadPlan`` from the video memory the Worker may use, the allocation's slots and the Gateway context ceiling."""
        gpu = await asyncio.to_thread(gpu_memory_gb)
        free = 0 if gpu is None else int(gpu[1] * _GIB)
        try:
            held = (await adapter.memory()).get(model)  # a model that is already loaded holds memory that is free for its own reload
        except Exception:  # noqa: BLE001
            held = None
        total = free + (held.vram_bytes if held is not None else 0)
        budget = vram_budget(total, self._safety_settings.safety_free_bytes)
        slots = self._allocation_slots.get(model) or self.settings.limit_for(model)
        cap = context_cap(adapter.profile_for(model)[1])  # the profile's ``ctx_size`` caps the context, never raises it
        ceiling = self._context_ceiling if cap is None else max(1, min(self._context_ceiling, cap))
        options = clean_options(adapter.profile_for(model)[1])  # the KV cache types of the profile change the KV size
        return await asyncio.to_thread(
            lambda: build_load_plan(
                path, budget_bytes=budget, slots=slots, ceiling=ceiling, min_context=min(self._min_context, ceiling),
                cache_type_k=str(options.get("cache_type_k", "f16")), cache_type_v=str(options.get("cache_type_v", "f16")),
            )
        )

    def _runtime_for(self, model: str, arguments: dict[str, Any], llama_ok: bool = True) -> Optional[str]:
        """The runtime for a model that is not served yet, or ``None`` when the runtime the allocation names cannot serve.

        The allocation may name a runtime. Otherwise the Worker prefers llama.cpp, then Ollama, then vLLM among the
        runtimes that can take a download now: llama.cpp once its adapter can install models, Ollama in the modes
        ``auto`` and ``ollama``, vLLM in mode ``vllm`` or in ``auto`` when vLLM is there and the profile has arguments
        (or the allocation names vLLM).
        """
        mode = self.settings.runtime
        named = self._allocation_runtimes.get(model)
        can: set[str] = set()
        if mode in ("auto", "ollama"):
            can.add("ollama")
        if mode == "vllm" or (mode == "auto" and self._vllm.available() and (arguments or named == "vllm")):
            can.add("vllm")
        llama = self._manager.adapter(self._llamacpp.name)
        if llama_ok and llama is not None and _can(llama, INSTALL_CAPABILITY):
            can.add(self._llamacpp.name)
        return choose_runtime(can, named)

    async def _stop_unallocated(self) -> None:
        """Stop the vLLM processes of models that left the allocation, when no job uses them."""
        for model in self._vllm.running():
            if self._allocation is not None and model in self._allocation:
                continue
            while any(m == model for m in self._job_model.values()):
                await asyncio.sleep(CONTROL_POLL_SECONDS)
            await self._vllm.stop(model)

    async def _send_models(self, ws) -> None:
        registry = self._registry
        if registry is None:
            return
        models = await self._announce()
        self._last_capacity = None
        await self._send(ws, {"type": "models", "models": models})
        self._status(True)

    async def _cancel_allocation(self) -> None:
        task, self._allocation_task = self._allocation_task, None
        if task is not None and not task.done() and task is not asyncio.current_task():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    # -- benchmark ---------------------------------------------------------------------
    def _measuring(self) -> bool:
        """A benchmark runs here (asked by the server or started by the CLI): no new job is accepted."""
        return self._benchmark_task is not None and not self._benchmark_task.done() or state.benchmark_active()

    async def _benchmark(self, ws, message: dict[str, Any]) -> None:
        """Measure one model when no job is running, then report the result. Never logs prompts or answers."""
        model = str(message.get("model") or "")
        self._last_capacity = None  # ready 0 on the next control tick, so the server stops assigning
        try:
            adapter = self._adapter_for(model) if self._registry and model in self._announced else None
            if adapter is None or not (hasattr(adapter, "stream_chat") or hasattr(adapter, "astream_chat")):
                raise BenchmarkError("model_not_available")
            while self._jobs:  # jobs in progress finish first
                await asyncio.sleep(CONTROL_POLL_SECONDS)
            if adapter.name == self._llamacpp.name:  # a managed runtime loads the model on request: do it before the warm-up
                failure = await self._load_checked(adapter, "", model)
                if failure is not None:
                    raise BenchmarkError(str(failure.get("code") or "runtime_unavailable"))
            report = await run_benchmark(
                adapter, model, prompt_count=_env_int("PLEIADES_BENCHMARK_PROMPTS"), max_tokens=_env_int("PLEIADES_BENCHMARK_MAX_TOKENS")
            )
            payload = {"type": "benchmark_result", **report.as_payload()}
        except asyncio.CancelledError:
            raise
        except BenchmarkError as exc:
            payload = {"type": "benchmark_result", "model": model, "error": exc.code}
        except Exception:  # noqa: BLE001 - a failed measurement must not stop the worker
            logger.exception("benchmark failed")
            payload = {"type": "benchmark_result", "model": model, "error": "worker_error"}
        finally:
            self._last_capacity = None
        await self._send(ws, payload)

    async def _cancel_benchmark(self) -> None:
        task, self._benchmark_task = self._benchmark_task, None
        if task is not None and not task.done():
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)

    def _capacity(self) -> int:
        return self.settings.total_capacity(list(self._announced))

    async def _cancel_jobs(self) -> None:
        for job_id in list(self._jobs):
            await self._cancel(job_id)

    async def _send(self, ws, message: dict[str, Any]) -> None:
        try:
            await ws.send(json.dumps(message))
        except ConnectionClosed:
            pass

    def _status(self, connected: bool) -> None:
        state.write_status(
            connected=connected,
            name=self.name,
            worker_id=self.worker_id,
            active_jobs=len(self._jobs),
            capacity=self._capacity(),
            models=sorted(self._announced),
            connected_since=self._connected_since,
            last_error=self._last_error,
            paused=self._pause_active(),
            owner_use=self._owner_status,  # {"models": [...], "idle_remaining_seconds": N} or None; read by `status`
        )


def _env_int(name: str) -> Optional[int]:
    """A positive integer from the environment, or ``None`` (shortens a benchmark asked by the server)."""
    try:
        value = int(os.environ.get(name, ""))
    except ValueError:
        return None
    return value if value > 0 else None


def _resume_of(resume: Any) -> tuple[str, int]:
    """The answer already generated and the ``seq`` of the next chunk, from the ``resume`` field of ``assign``."""
    if not isinstance(resume, dict):
        return "", 0
    text = resume.get("text")
    next_seq = resume.get("next_seq")
    return (text if isinstance(text, str) else ""), (next_seq if isinstance(next_seq, int) and next_seq >= 0 else 0)


def _error(job_id: str, code: str, message: str, retryable: bool) -> dict[str, Any]:
    return {"type": "error", "job_id": job_id, "code": code, "message": message, "retryable": retryable}
