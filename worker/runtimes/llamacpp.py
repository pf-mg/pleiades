"""Managed llama.cpp runtime: one Llama_Server child process per loaded model.

Each server binds to loopback on a free random port and uses a random API key. The key is
kept in memory only and never logged: log lines use ``redact_args``. The context size is
fixed when the process starts, so a different context restarts the process. Process
spawning, HTTP and ``nvidia-smi`` are injected so tests run without a real binary.
"""
from __future__ import annotations

import asyncio
import json
import logging
import secrets
import shutil
import socket
import subprocess
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, AsyncIterator, Awaitable, Callable, Protocol

import httpx

from .base import (
    OUT_OF_MEMORY,
    STATUS_AVAILABLE,
    Chunk,
    ModelEntry,
    ModelMemory,
    RuntimeInfo,
    RuntimeStreamError,
    is_out_of_memory,
)
from .llamacpp_args import LOOPBACK_HOST, InvalidOptions, build_llama_server_args, clean_options, redact_args, restart_delay
from .llamacpp_install import OFFICIAL, InstallError, build_root, get_current, installed_builds, valid_variant_name
from .model_fetch import HfArtifact, ModelFetcher, installed_models, remove_reference

logger = logging.getLogger(__name__)

NAME = "llamacpp"
MAX_RESTARTS = 5
START_TIMEOUT_SECONDS = 600.0
_MIB = 1024 * 1024


class ProcessHandle(Protocol):
    pid: int

    def poll(self) -> int | None: ...
    def terminate(self) -> None: ...
    def kill(self) -> None: ...
    def wait(self, timeout: float | None = None) -> int: ...


Spawn = Callable[[list[str]], ProcessHandle]
BuildInstaller = Callable[[Path, str], Path]  # (root, variant) -> version folder; ``llamacpp_setup.install_llamacpp``
HttpFactory = Callable[[], httpx.AsyncClient]
GpuApps = Callable[[], dict[int, int]]  # pid -> bytes of video memory
Sleep = Callable[[float], Awaitable[None]]


def default_spawn(command: list[str]) -> ProcessHandle:
    from cli.procflags import NO_WINDOW

    return subprocess.Popen(  # noqa: S603 - command is built by build_llama_server_args
        command,
        stdin=subprocess.DEVNULL,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=NO_WINDOW,
    )


def default_http() -> httpx.AsyncClient:
    return httpx.AsyncClient(trust_env=False, timeout=httpx.Timeout(600.0, connect=5.0))


def free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind((LOOPBACK_HOST, 0))
        return int(sock.getsockname()[1])


def nvidia_smi_process_memory() -> dict[int, int]:
    """Video memory per process id in bytes. Empty when ``nvidia-smi`` is missing or reports no figure."""
    exe = shutil.which("nvidia-smi")
    if not exe:
        return {}
    try:
        from cli.procflags import NO_WINDOW

        out = subprocess.run(
            [exe, "--query-compute-apps=pid,used_memory", "--format=csv,noheader,nounits"],
            capture_output=True, text=True, timeout=5, check=False,
            stdin=subprocess.DEVNULL, creationflags=NO_WINDOW,
        ).stdout
    except (OSError, subprocess.SubprocessError):
        return {}
    result: dict[int, int] = {}
    for line in out.splitlines():
        parts = [p.strip() for p in line.split(",")]
        if len(parts) != 2:
            continue
        try:
            result[int(parts[0])] = result.get(int(parts[0]), 0) + int(float(parts[1]) * _MIB)
        except ValueError:
            continue  # "[N/A]" under some Windows drivers
    return result


def default_build_installer(root: Path, variant: str) -> Path:
    from .llamacpp_setup import install_llamacpp  # noqa: PLC0415 - the real download and start check

    return install_llamacpp(root, variant=variant)


@dataclass(frozen=True)
class LlamaLoadPlan:
    """What ``load`` needs: the GGUF file, the context size and the number of parallel slots."""
    model_path: str
    context: int
    parallel: int = 1


@dataclass(frozen=True)
class LoadResult:
    model: str
    context: int


@dataclass
class _Server:
    model: str
    plan: Any
    process: ProcessHandle
    port: int
    key: str
    context: int
    parallel: int
    weights_bytes: int
    failures: int = 0
    failed: bool = False
    build: str | None = None  # the named build this process runs; None is the official build
    options: Any = None


def _field(source: Any, name: str, default: Any = None) -> Any:
    if isinstance(source, dict):
        return source.get(name, default)
    return getattr(source, name, default)


class LlamaCppAdapter:
    name = NAME
    managed = True

    def __init__(
        self,
        root: Path,
        spawn: Spawn = default_spawn,
        http: HttpFactory = default_http,
        gpu_apps: GpuApps = nvidia_smi_process_memory,
        pick_port: Callable[[], int] = free_port,
        make_key: Callable[[], str] = lambda: secrets.token_urlsafe(32),
        sleep: Sleep = asyncio.sleep,
        clock: Callable[[], float] = time.monotonic,
        start_timeout: float = START_TIMEOUT_SECONDS,
        max_restarts: int = MAX_RESTARTS,
        on_failure: Callable[[str, str], None] | None = None,
        fetcher: ModelFetcher | None = None,
        build_installer: BuildInstaller = default_build_installer,
    ):
        self.root = Path(root)
        self._build_installer = build_installer
        self._settings: dict[str, tuple[str | None, dict[str, Any]]] = {}  # model -> (build, options) of its profile
        self.models_dir = self.root / "models"  # <owner>__<repo>/<revision>/<file>, see ``model_fetch``
        self.fetcher = fetcher or ModelFetcher(self.models_dir)
        self._plans: dict[str, Any] = {}  # model -> LlamaLoadPlan chosen from the allocation (``set_plan``)
        self._spawn, self._http, self._gpu_apps = spawn, http, gpu_apps
        self._pick_port, self._make_key = pick_port, make_key
        self._sleep, self._clock = sleep, clock
        self._start_timeout, self._max_restarts = start_timeout, max_restarts
        self._on_failure = on_failure
        self._servers: dict[str, _Server] = {}
        self._lock = asyncio.Lock()
        self._install_lock = asyncio.Lock()

    # -- discovery -------------------------------------------------------
    def executable(self, build: str | None = None) -> Path | None:
        """The ``llama-server`` of a build: the official one by default, a named one side by side under ``builds/<name>``."""
        if build and build != OFFICIAL and not valid_variant_name(build):
            return None
        current = get_current(build_root(self.root, build))
        if current is None:
            return None
        for exe in ("llama-server.exe", "llama-server"):
            for found in current.rglob(exe):
                if found.is_file():
                    return found
        return None

    def builds(self) -> list[dict[str, str]]:
        """``{variant, version, commit}`` of every build that is installed and has a server executable."""
        return [b for b in installed_builds(self.root) if self.executable(b["variant"]) is not None]

    async def discover(self) -> RuntimeInfo | None:
        builds = self.builds()
        if not builds:
            return None
        main = next((b for b in builds if b["variant"] == OFFICIAL), builds[0])
        return RuntimeInfo(NAME, version=main["version"], managed=True, backend="cuda", status=STATUS_AVAILABLE, builds=tuple(builds))

    async def ensure_build(self, build: str | None) -> None:
        """Make the named build available, installing it on demand with the verified, side-by-side installer.

        The official build (``None``) is never installed here. Raises ``InstallError`` (its ``code`` is the Error_Code)
        when the name is unknown, has no asset for this system, or fails the hash or the start check.
        """
        if not build or build == OFFICIAL or self.executable(build) is not None:
            return
        async with self._install_lock:
            if self.executable(build) is None:  # another allocation may have installed it meanwhile
                await asyncio.to_thread(self._build_installer, self.root, build)
            if self.executable(build) is None:
                raise InstallError("the installed build has no llama-server")

    def capabilities(self) -> frozenset[str]:
        return frozenset({"chat", "stream", "reasoning", "vram_report", "install_model"})

    # -- lifecycle -------------------------------------------------------
    def set_profile(self, model: str, build: str | None, options: Any = None) -> None:
        """The llama.cpp build and allow-listed server defaults of the model profile (from the allocation or the push).

        Raises ``InvalidOptions`` for an option outside the allow-list and ``InstallError`` for a malformed build name.
        """
        clean = clean_options(options)
        if build is not None and not isinstance(build, str):
            raise InstallError("unknown llama.cpp variant")
        if build and build != OFFICIAL and not valid_variant_name(build):
            raise InstallError("unknown llama.cpp variant")
        self._settings[model] = (build if build and build != OFFICIAL else None, clean)

    def profile_for(self, model: str) -> tuple[str | None, dict[str, Any]]:
        return self._settings.get(model, (None, {}))

    def _launch(self, model: str, plan: Any, failures: int = 0) -> _Server:
        build, options = self.profile_for(model)
        exe = self.executable(build)
        if exe is None:
            raise RuntimeStreamError("runtime_not_installed" if build is None else "llamacpp_build_not_installed", retryable=False)
        model_path = str(_field(plan, "model_path"))
        context = int(_field(plan, "context"))
        parallel = int(_field(plan, "parallel", 1) or 1)
        port, key = self._pick_port(), self._make_key()
        try:
            args = build_llama_server_args(model_path, port, key, context, parallel, options)
            from cli.gpu_only import assert_gpu_only_args  # noqa: PLC0415 - every start is checked, whatever the options

            assert_gpu_only_args(args)
        except InvalidOptions as exc:
            raise RuntimeStreamError(exc.code, retryable=False) from None
        except ValueError:
            raise RuntimeStreamError("runtime_not_gpu_only", retryable=False) from None
        logger.info("Starting llama-server: %s", " ".join(redact_args([str(exe), *args])))
        process = self._spawn([str(exe), *args])
        try:
            weights = Path(model_path).stat().st_size
        except OSError:
            weights = 0
        return _Server(model, plan, process, port, key, context, parallel, weights, failures, build=build, options=options)

    def _url(self, server: _Server, path: str) -> str:
        return f"http://{LOOPBACK_HOST}:{server.port}{path}"

    async def _wait_ready(self, server: _Server) -> None:
        deadline = self._clock() + self._start_timeout
        async with self._http() as client:
            while True:
                if server.process.poll() is not None:
                    raise RuntimeStreamError("runtime_exited", retryable=True)
                try:
                    res = await client.get(self._url(server, "/health"), headers=_auth(server), timeout=5)
                    if res.status_code == 200:
                        return
                except httpx.HTTPError:
                    pass
                if self._clock() >= deadline:
                    raise RuntimeStreamError("runtime_start_timeout", retryable=True)
                await self._sleep(0.5)

    # -- model management ------------------------------------------------
    async def install_model(self, model: str, *, artifact: Any = None, progress: Callable[[int, int], None] | None = None) -> str:
        """Download and verify the GGUF file of ``model`` (a ``hf.co/...`` reference). Raises ``FetchError``. Returns the path."""
        item = artifact if isinstance(artifact, HfArtifact) else HfArtifact.from_wire(artifact)
        path = await self.fetcher.fetch(item, model, progress)
        return str(path)

    def is_installed(self, model: str, artifact: Any = None) -> bool:
        """Whether ``model`` is on disk: the given revision when an artifact is given, else any revision."""
        if artifact is not None:
            item = artifact if isinstance(artifact, HfArtifact) else HfArtifact.from_wire(artifact)
            return self.fetcher.is_installed(item)
        return self.model_path(model) is not None

    def model_path(self, model: str, artifact: Any = None) -> str | None:
        """The file of ``model``: the given revision when an artifact is given, else the newest installed one."""
        if artifact is not None:
            item = artifact if isinstance(artifact, HfArtifact) else HfArtifact.from_wire(artifact)
            return str(item.path(self.models_dir)) if self.fetcher.is_installed(item) else None
        for item in installed_models(self.models_dir):
            if item.reference == model:
                return str(item.path)
        return None

    def installed(self) -> list[tuple[str, int]]:
        """``(reference, size in bytes)`` of every installed model, for the installed inventory."""
        return [(i.reference, i.size) for i in installed_models(self.models_dir)]

    def set_plan(self, model: str, plan: Any) -> None:
        self._plans[model] = plan

    def plan_for(self, model: str) -> Any:
        return self._plans.get(model)

    async def remove_model(self, model: str) -> int:
        """Stop the server of ``model`` and delete its files. Returns the number of files removed."""
        await self.unload(model)
        self._plans.pop(model, None)
        self._settings.pop(model, None)
        return await asyncio.to_thread(remove_reference, self.models_dir, model)

    async def load(self, model: str, plan: Any) -> LoadResult:
        if plan is None:
            plan = self._plans.get(model)  # the plan built when the allocation was applied
        if plan is None:
            raise RuntimeStreamError("runtime_model_not_planned", retryable=False)
        async with self._lock:
            existing = self._servers.get(model)
            context = int(_field(plan, "context"))
            same = existing is not None and (existing.build, existing.options) == self.profile_for(model)
            if existing and same and not existing.failed and existing.process.poll() is None and existing.context == context:
                return LoadResult(model, existing.context)
            if existing:
                await self._stop(existing)  # the context is fixed at start: a new context needs a new process
                del self._servers[model]
            server = self._launch(model, plan)
            try:
                await self._wait_ready(server)
            except BaseException:
                await self._stop(server)
                raise
            self._servers[model] = server
            return LoadResult(model, server.context)

    async def _stop(self, server: _Server) -> None:
        proc = server.process
        if proc.poll() is not None:
            return
        proc.terminate()
        try:
            await asyncio.to_thread(proc.wait, 10)
        except Exception:
            proc.kill()
            try:
                await asyncio.to_thread(proc.wait, 5)
            except Exception:
                logger.warning("llama-server for %s did not stop", server.model)

    async def unload(self, model: str) -> None:
        async with self._lock:
            server = self._servers.pop(model, None)
            if server:
                await self._stop(server)

    async def stop(self) -> None:
        """Stop every Llama_Server. Called when the Worker stops."""
        async with self._lock:
            servers, self._servers = list(self._servers.values()), {}
        for server in servers:
            await self._stop(server)

    async def supervise(self) -> list[str]:
        """Restart servers that exited, with back-off. A server over the restart limit is marked failed and reported.

        Returns the models that were restarted.
        """
        restarted: list[str] = []
        for model, server in list(self._servers.items()):
            if server.failed or server.process.poll() is None:
                continue
            failures = server.failures + 1
            if failures > self._max_restarts:
                server.failed = True
                self._report(model, "runtime_failed")
                continue
            self._report(model, "runtime_exited")
            await self._sleep(restart_delay(failures))
            async with self._lock:
                if self._servers.get(model) is not server:
                    continue
                fresh = self._launch(model, server.plan, failures)
                try:
                    await self._wait_ready(fresh)
                except RuntimeStreamError:
                    await self._stop(fresh)
                    server.failures = failures
                    continue
                self._servers[model] = fresh
                restarted.append(model)
        return restarted

    def _report(self, model: str, reason: str) -> None:
        logger.warning("llama-server for %s: %s", model, reason)
        if self._on_failure:
            self._on_failure(model, reason)

    def failed_models(self) -> list[str]:
        return [m for m, s in self._servers.items() if s.failed]

    # -- state -----------------------------------------------------------
    async def catalog(self) -> list[ModelEntry]:
        memory = await self.memory()
        entries = [
            ModelEntry(
                name=model, installed=True, loaded=True, context=server.context,
                size_bytes=server.weights_bytes, memory=memory.get(model),
            )
            for model, server in self._servers.items()
            if not server.failed and server.process.poll() is None
        ]
        live = {e.name for e in entries}
        for name, size in await asyncio.to_thread(self.installed):  # on disk, not in memory
            if name not in live:
                plan = self._plans.get(name)
                entries.append(ModelEntry(
                    name=name, installed=True, loaded=False, size_bytes=size,
                    context=int(_field(plan, "context")) if plan is not None else None,
                ))
        return entries

    async def memory(self) -> dict[str, ModelMemory]:
        """Video memory per loaded model: the server must answer, and ``nvidia-smi`` gives the bytes."""
        live = {m: s for m, s in self._servers.items() if not s.failed and s.process.poll() is None}
        if not live:
            return {}
        try:
            apps = await asyncio.to_thread(self._gpu_apps)
        except Exception:
            apps = {}
        result: dict[str, ModelMemory] = {}
        async with self._http() as client:
            for model, server in live.items():
                try:
                    res = await client.get(self._url(server, "/props"), headers=_auth(server), timeout=5)
                    res.raise_for_status()
                except httpx.HTTPError:
                    continue  # the server does not answer: no figure rather than a guess
                vram = apps.get(server.process.pid, 0)
                offloaded = max(0, server.weights_bytes - vram) if vram else 0
                result[model] = ModelMemory(vram_bytes=vram, offloaded_bytes=offloaded)
        return result

    # -- inference -------------------------------------------------------
    async def stream_chat(self, request: Any) -> AsyncIterator[Chunk]:
        model = str(_field(request, "model"))
        server = self._servers.get(model)
        if server is None or server.failed or server.process.poll() is not None:
            raise RuntimeStreamError("runtime_model_not_loaded", retryable=True)
        params = dict(_field(request, "params", None) or {})
        messages = list(_field(request, "messages", []))
        prefix = _field(request, "prefix", "")
        if prefix:  # the answer an interrupted job already produced: the model continues that last assistant message
            messages.append({"role": "assistant", "content": prefix})
        body = {**params, "model": model, "messages": messages, "stream": True,
                "stream_options": {"include_usage": True}}
        tools = _field(request, "tools", None)
        if tools:
            body["tools"] = tools
        timeout = float(_field(request, "timeout", 600) or 600)
        try:
            async with self._http() as client:
                async with client.stream(
                    "POST", self._url(server, "/v1/chat/completions"), json=body,
                    headers=_auth(server), timeout=timeout,
                ) as res:
                    if res.status_code >= 400:
                        text = (await res.aread()).decode("utf-8", "replace")
                        if is_out_of_memory(text):
                            raise RuntimeStreamError(OUT_OF_MEMORY, retryable=False)
                        raise RuntimeStreamError(f"runtime_http_{res.status_code}", retryable=res.status_code >= 500)
                    async for line in res.aiter_lines():
                        chunk = _parse_sse(line)
                        if chunk is _DONE:
                            return
                        if chunk is not None:
                            yield chunk  # type: ignore[misc]
        except httpx.TimeoutException as exc:
            raise RuntimeStreamError("runtime_timeout", retryable=True) from exc
        except httpx.HTTPError as exc:
            raise RuntimeStreamError("runtime_unreachable", retryable=True) from exc


_DONE = object()


def _auth(server: _Server) -> dict[str, str]:
    return {"Authorization": f"Bearer {server.key}"}


def _parse_sse(line: str) -> Chunk | object | None:
    line = line.strip()
    if not line.startswith("data:"):
        return None
    data = line[5:].strip()
    if data == "[DONE]":
        return _DONE
    try:
        event = json.loads(data)
    except ValueError:
        return None
    if not isinstance(event, dict):
        return None
    usage = event.get("usage") if isinstance(event.get("usage"), dict) else None
    choices = event.get("choices") or []
    choice = choices[0] if choices and isinstance(choices[0], dict) else {}
    delta = choice.get("delta") if isinstance(choice.get("delta"), dict) else {}
    chunk = Chunk(
        content=delta.get("content") or "",
        reasoning=delta.get("reasoning_content") or "",
        finish_reason=choice.get("finish_reason"),
        tool_calls=list(delta.get("tool_calls") or []),
        usage={"prompt_tokens": int(usage.get("prompt_tokens") or 0), "completion_tokens": int(usage.get("completion_tokens") or 0)} if usage else None,
    )
    if not (chunk.content or chunk.reasoning or chunk.tool_calls or chunk.finish_reason or chunk.usage):
        return None
    return chunk
