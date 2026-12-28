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

from runtimes.base import RuntimeStreamError
from runtimes.ollama import OllamaRuntime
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
    pull_ollama_model,
    refuse_cloud_model,
)
from .model_push import ModelOperations, find_installed, installed_inventory, valid_mirror
from .gpu_planner import effective_usable_gb, plan_load, reported_free_gb, residency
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
from .system_info import collect_hardware, gpu_memory_gb, gpu_utilization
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
VERSION = "1.1.0"
# What this build supports. The Gateway refuses a ``hello`` that lacks any of the three (``agent_too_old``).
CAPABILITIES = ("model_push", "auto_update", "timed_pause")
HEARTBEAT_SECONDS = 15
CONTROL_POLL_SECONDS = 1.0
MIN_BACKOFF, MAX_BACKOFF = 1.0, 30.0
CLOSE_REPLACED = 4000
MAX_CONCURRENCY = 256
_GIB = 1024**3


def _is_ollama(adapter) -> bool:
    return getattr(adapter, "name", "") == "ollama" and hasattr(adapter, "loaded") and hasattr(adapter, "unload")


class FatalError(Exception):
    """The agent must stop instead of retrying (for example the server refused the token)."""


@dataclass
class RuntimeSettings:
    ollama_url: str = "http://127.0.0.1:11434"
    vllm_url: str = "http://127.0.0.1:8001"
    vllm_api_key: str = field(default="", repr=False)
    runtime: str = "auto"  # auto, ollama or vllm
    mode: str = "strict"  # strict or warn_only
    max_concurrency: int = 1  # default per model
    model_concurrency: dict[str, int] = field(default_factory=dict)  # per-model overrides
    models: tuple[str, ...] = ()  # empty: announce every model the runtime lists
    timeout_seconds: int = 600
    model_sources: tuple[str, ...] = DEFAULT_SOURCES  # where an allocation may download models from
    vllm_command: list[str] = field(default_factory=lambda: ["vllm"])
    vllm_start_timeout: float = DEFAULT_VLLM_START_TIMEOUT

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
            runtime=str(pick("PLEIADES_WORKER_RUNTIME", "runtime", "auto")).lower(),
            mode=str(pick("PLEIADES_WORKER_MODE", "mode", "strict")).lower(),
            max_concurrency=max(1, min(MAX_CONCURRENCY, concurrency)),
            models=tuple(m for m in listed if m),
            model_sources=parse_sources(os.environ.get("PLEIADES_MODEL_SOURCES")),
            vllm_command=parse_command(os.environ.get("PLEIADES_VLLM_COMMAND")),
            vllm_start_timeout=_float_env("PLEIADES_VLLM_START_TIMEOUT", DEFAULT_VLLM_START_TIMEOUT),
        )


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


def _float_env(name: str, default: float) -> float:
    try:
        value = float(os.environ.get(name, ""))
    except ValueError:
        return default
    return value if value > 0 else default


def build_registry(settings: RuntimeSettings, vllm: Optional[VllmRuntime] = None) -> RuntimeRegistry:
    return RuntimeRegistry(
        {
            "ollama": OllamaRuntime(settings.ollama_url),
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
        self._allocation_task: Optional[asyncio.Task] = None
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
        # One vLLM adapter for the whole life of the agent, so the processes survive a reconnection.
        self._vllm_adapter = VllmRuntime(settings.vllm_url, settings.vllm_api_key or None)
        self._vllm = VllmProcesses(self._vllm_adapter, settings.vllm_command, settings.vllm_start_timeout)

    # -- public ------------------------------------------------------------------------
    async def run(self) -> None:
        """Connect and serve until ``stop`` is set. Reconnects with backoff after any failure."""
        backoff = MIN_BACKOFF
        state.discard_invalid_pause()  # an unlimited pause of an earlier build has no deadline: the Gateway state decides
        self._updater.startup()  # markers of an earlier update: confirmed or reported after the first ``policy``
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
            await self._vllm.stop_all()  # processes this agent started leave with it

    # -- one connection ----------------------------------------------------------------
    async def _session(self) -> None:
        settings = self.settings
        registry = await asyncio.to_thread(build_registry, settings, self._vllm_adapter)
        self._registry = registry
        security = await asyncio.to_thread(security_reports, settings, registry)
        self._security = security
        models = announce(settings, registry, security, self._allocation)
        self._announced = {m["name"]: m["runtime"] for m in models}
        if not registry.active_runtimes():
            logger.warning("no local runtime answered; connecting with no models")
        hello: dict[str, Any] = {
            "type": "hello",
            "version": VERSION,
            "capabilities": list(CAPABILITIES),
            "runtimes": [a.name for a in registry.active_runtimes()],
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
        try:
            ws = await websockets.connect(
                self.url,
                additional_headers={"Authorization": f"Bearer {self._token}"},
                open_timeout=15,
                ssl=context_for(self.url),  # verified TLS handshake first; the token header goes out after it
                max_size=8 * 1024 * 1024,
                proxy=server_proxy_url(self.url),  # the corporate proxy carries only this connection
            )
        except InvalidStatus as exc:
            if exc.response.status_code in (401, 403):
                raise FatalError("the server refused the worker token (revoked or invalid)") from None
            raise
        async with ws:
            await ws.send(json.dumps(hello))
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
            beat: dict[str, Any] = {"type": "heartbeat", "load": len(self._jobs) / self._capacity()}
            loaded = await self._ollama_loaded()
            if loaded is not None:
                beat["loaded"] = loaded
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
        current = {m["name"] for m in announce(self.settings, registry, self._security, self._allocation)}
        if current != set(self._announced):
            await self._send_models(ws)

    async def _control(self, ws) -> None:
        """Send ``ready`` whenever the pause flag or the free capacity changes.

        ``capacity`` is the number of free slots. ``paused`` tells the server apart a paused worker from a busy one
        (every slot in use), which stays online and keeps its models listed.
        """
        while True:
            paused = self._pause_active() or self._measuring()
            # Owner use and a swap report capacity 0 with ``paused`` false: the server reads "busy", not "paused".
            capacity = ready_capacity(
                paused, self._owner_use, self._swapping or self._draining, self._capacity(), len(self._jobs)
            )
            if (capacity, paused) != self._last_capacity:
                self._last_capacity = (capacity, paused)
                await self._send(ws, {"type": "ready", "capacity": capacity, "paused": paused})
                self._status(True)
            await asyncio.sleep(CONTROL_POLL_SECONDS)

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
        adapter = self._registry.resolve(model) if self._registry else None
        if adapter is None or adapter.name != runtime_name or not hasattr(adapter, "astream_chat"):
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
        extra = {"prefix": prefix} if prefix else {}
        stream = None
        try:
            gpu_checked = not _is_ollama(adapter)
            was_loaded = False
            if not gpu_checked:
                refusal, was_loaded = await self._prepare_load(adapter, job_id, model, timeout)
                if refusal is not None:
                    await self._send(ws, refusal)
                    return
            stream = adapter.astream_chat(model, messages, params, timeout=timeout, **extra)
            async for event in stream:
                if not gpu_checked:
                    gpu_checked = True
                    if not was_loaded:  # a new load: the weights must sit entirely in VRAM
                        failure = await self._check_residency(adapter, job_id, model)
                        if failure is not None:
                            await self._send(ws, failure)
                            return
                if event.delta or event.reasoning_delta or event.tool_calls:
                    chunk: dict[str, Any] = {"type": "chunk", "job_id": job_id, "seq": seq}
                    if event.delta:
                        chunk["delta"] = event.delta
                    if event.reasoning_delta:
                        chunk["reasoning_delta"] = event.reasoning_delta
                    if event.tool_calls:
                        chunk["tool_calls"] = event.tool_calls
                    await self._send(ws, chunk)
                    self._seq[job_id] = seq
                    seq += 1
                if event.finish_reason is not None:
                    await self._send(
                        ws,
                        {"type": "done", "job_id": job_id, "finish_reason": event.finish_reason, "usage": event.usage or {}},
                    )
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
        """Models in Ollama memory (``name``, ``size``, ``size_vram``), or ``None`` when unknown."""
        adapter = next((a for a in (self._registry.active_runtimes() if self._registry else []) if _is_ollama(a)), None)
        if adapter is None:
            return None
        try:
            return await asyncio.to_thread(adapter.loaded)
        except Exception:  # noqa: BLE001
            return None

    async def _hardware(self) -> dict[str, Any]:
        """Hardware report whose free VRAM adds back the VRAM held by Resident_Models (allocated models only)."""
        hardware = await asyncio.to_thread(collect_hardware)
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

        Fails closed: when ``/api/ps`` fails the job is refused with a retryable error and never runs.
        """
        required, usable = self._fit_entry(model)
        deadline = time.monotonic() + timeout
        while True:
            async with self._load_lock:
                try:
                    loaded = await asyncio.to_thread(adapter.loaded)
                except Exception:  # noqa: BLE001
                    logger.warning("ollama /api/ps failed; the job is refused")
                    return _error(job_id, "runtime_unavailable", "The runtime memory state is unknown.", True), False
                was_loaded = any(m["name"] == model for m in loaded)
                if required is None or usable is None:
                    return None, was_loaded  # no figures from the gateway: nothing to plan
                busy = {m for j, m in self._job_model.items() if j != job_id}
                busy |= set(self._foreign_in([m["name"] for m in loaded]))  # protected: never unloaded for a job
                memory = await asyncio.to_thread(gpu_memory_gb)
                plan_usable = usable
                if memory is not None:
                    plan_usable = effective_usable_gb(usable, memory[1], sum(m.get("size_vram", 0) for m in loaded) / _GIB)
                plan = plan_load(model, {m["name"]: m["size"] / _GIB for m in loaded}, busy, required, plan_usable)
                if not plan.wait:
                    try:
                        for name in plan.unload:
                            await asyncio.to_thread(adapter.unload, name)
                    except Exception:  # noqa: BLE001
                        logger.warning("ollama unload failed; the job is refused")
                        return _error(job_id, "runtime_unavailable", "A model could not be unloaded.", True), False
                    return None, was_loaded
            if time.monotonic() >= deadline:
                return _error(job_id, "worker_busy", "The GPU is held by busy models.", True), False
            await asyncio.sleep(CONTROL_POLL_SECONDS)  # a busy model has to end first

    async def _check_residency(self, adapter, job_id: str, model: str) -> Optional[dict[str, Any]]:
        """After a new load: unload and fail with ``model_offloaded`` when residency < 1. Fails closed on ``/api/ps`` errors."""
        try:
            loaded = await asyncio.to_thread(adapter.loaded)
        except Exception:  # noqa: BLE001
            logger.warning("ollama /api/ps failed after the load; the job is refused")
            return _error(job_id, "runtime_unavailable", "The runtime memory state is unknown.", True)
        item = next((m for m in loaded if m["name"] == model), None)
        if item is None:
            return _error(job_id, "runtime_unavailable", "The model is not in memory.", True)
        if residency(item["size"], item["size_vram"]) >= 1:
            return None
        logger.warning("model %s is not entirely in GPU memory; unloading it", model)
        try:
            await asyncio.to_thread(adapter.unload, model)
        except Exception:  # noqa: BLE001
            logger.warning("ollama unload failed for an offloaded model")
        return _error(job_id, "model_offloaded", "The model did not fit entirely in GPU memory.", True)

    # -- Owner use (Ollama) -------------------------------------------------------------
    def _foreign_in(self, names: list[str]) -> tuple[str, ...]:
        """The loaded models that are not in the allocation. Empty when the worker is not managed."""
        allocation = self._allocation
        if allocation is None:
            return ()
        return foreign_models(names, {n for n in names if _allocated(n, allocation)})

    def _ollama_adapter(self):
        return next((a for a in (self._registry.active_runtimes() if self._registry else []) if _is_ollama(a)), None)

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
        reader = getattr(adapter, "ps", None) or adapter.loaded
        try:
            raw = await asyncio.to_thread(reader)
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
        self._set_owner_use(bool(foreign), foreign, max(0.0, OWNER_IDLE_SECONDS - idle))
        decision = decide_swap(
            names, allocated, set(self._job_model.values()), self._activity.restore_set, self._activity.last_activity,
            now, OWNER_IDLE_SECONDS, self._last_swap, MIN_SWAP_INTERVAL_SECONDS, self._pause_active(),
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
                        await asyncio.to_thread(adapter.unload, name)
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
                loaded = await asyncio.to_thread(adapter.loaded)
                memory = await asyncio.to_thread(gpu_memory_gb)
                plan_usable = usable
                if memory is not None:
                    plan_usable = effective_usable_gb(usable, memory[1], sum(m.get("size_vram", 0) for m in loaded) / _GIB)
                busy = {m for m in self._job_model.values()}
                plan = plan_load(model, {m["name"]: m["size"] / _GIB for m in loaded}, busy, required, plan_usable)
                if plan.wait:
                    logger.warning("swap: model %s was not restored, the GPU is held by busy models", model)
                    return
                for name in plan.unload:
                    await asyncio.to_thread(adapter.unload, name)
            await asyncio.to_thread(adapter.load, model)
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
        """The Installed_Inventory from the Ollama adapter's last listing, or ``None`` when Ollama did not answer."""
        adapter = next((a for a in registry.active_runtimes() if _is_ollama(a)), None)
        if adapter is None:
            return None
        sizes: dict[str, int] = getattr(adapter, "model_sizes", {}) or {}
        remote = getattr(adapter, "cloud_models", None) or frozenset()
        names = registry.models_for(adapter.name)
        return installed_inventory([{"name": n, "size": sizes.get(n), **({"remote_host": "cloud"} if n in remote else {})} for n in names])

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
        adapter = self._ollama_adapter()
        if adapter is not None:
            await asyncio.to_thread(adapter.unload, model)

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
            if message.get("managed"):
                wanted = {}
                for item in message.get("models") or []:
                    if isinstance(item, dict) and isinstance(item.get("model"), str) and item["model"].strip():
                        args = item.get("vllm_args")
                        wanted[item["model"].strip()] = dict(args) if isinstance(args, dict) else {}
            self._allocation = None if wanted is None else set(wanted)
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
            if self._runtime_for(model, arguments) == "ollama":
                await refuse_cloud_model(settings.ollama_url, model)  # before the resolve check: an installed cloud entry is not ready
            if registry.resolve(model) is None and registry.resolve(f"{model}:latest") is None:
                runtime = self._runtime_for(model, arguments)
                check_source(model, runtime, settings.model_sources)
                async with self._pull_lock:  # a Model_Push and an Allocation pull never download together
                    if runtime == "ollama":
                        await pull_ollama_model(settings.ollama_url, model)
                    else:
                        await self._vllm.start(model, arguments)
                self._hardware_dirty = True
                await asyncio.to_thread(registry.refresh)
            if registry.resolve(model) is None and registry.resolve(f"{model}:latest") is None:
                return {"model": model, "status": FAILED, "code": "model_not_available"}
            return {"model": model, "status": READY}
        except AllocationRefusedError as exc:
            logger.warning("model %s refused: %s", model, exc.code)
            return {"model": model, "status": REFUSED, "code": exc.code}
        except asyncio.CancelledError:
            raise
        except Exception as exc:  # noqa: BLE001
            code = str(exc) if isinstance(exc, RuntimeError) and str(exc).startswith(("vllm_", "pull_")) else "allocation_failed"
            logger.warning("model %s could not be prepared: %s", model, code)
            return {"model": model, "status": FAILED, "code": code}

    def _runtime_for(self, model: str, arguments: dict[str, Any]) -> str:
        """Ollama or vLLM for a model that is not served yet: the configured runtime, else vLLM only for a profile with arguments."""
        mode = self.settings.runtime
        if mode in ("ollama", "vllm"):
            return mode
        return "vllm" if arguments and self._vllm.available() else "ollama"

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
        models = announce(self.settings, registry, self._security, self._allocation)
        self._announced = {m["name"]: m["runtime"] for m in models}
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
            adapter = self._registry.resolve(model) if self._registry and model in self._announced else None
            if adapter is None or not hasattr(adapter, "astream_chat"):
                raise BenchmarkError("model_not_available")
            while self._jobs:  # jobs in progress finish first
                await asyncio.sleep(CONTROL_POLL_SECONDS)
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
