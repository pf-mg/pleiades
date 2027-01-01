"""Apply a model allocation sent by the server.

* Ollama: ``ollama pull`` (the ``/api/pull`` route) for a model that is not installed. A model that leaves the
  allocation is no longer announced. It is never deleted from the disk.
* vLLM: one ``vllm serve`` process per model, bound to 127.0.0.1 on its own port, with a random API key and the
  arguments of the model profile. Only the arguments in ``VLLM_ARGUMENTS`` are accepted, so the server cannot change
  the host, the key or load custom code. A process leaves with its model.
* Downloads only come from the sources in ``PLEIADES_MODEL_SOURCES`` (host names, comma separated). The default is
  ``ollama.com,huggingface.co``. ``local`` allows a vLLM model given as a path on this machine.

Nothing here logs prompts or answers. Only model names and error codes are logged.
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import re
import secrets
import shlex
import shutil
import socket
import subprocess
import time
from dataclasses import dataclass, field
from typing import Any, Mapping, Optional

import httpx

from runtimes.vllm import VllmRuntime

from .procflags import NO_WINDOW

logger = logging.getLogger("pleiades.worker")

DEFAULT_SOURCES = ("ollama.com", "huggingface.co")
LOCAL_SOURCE = "local"
SOURCE_ALIASES = {"registry.ollama.ai": "ollama.com", "hf.co": "huggingface.co"}
DEFAULT_VLLM_START_TIMEOUT = 900.0
PULL_TIMEOUT_SECONDS = 4 * 3600.0

READY, REFUSED, FAILED = "ready", "refused", "failed"

# vLLM arguments a profile may set, with the type of each value.
VLLM_ARGUMENTS: dict[str, type] = {
    "tensor_parallel_size": int,
    "pipeline_parallel_size": int,
    "gpu_memory_utilization": float,
    "max_model_len": int,
    "max_num_seqs": int,
    "max_num_batched_tokens": int,
    "dtype": str,
    "quantization": str,
    "kv_cache_dtype": str,
    "enforce_eager": bool,
    "enable_prefix_caching": bool,
    "reasoning_parser": str,
}
# vLLM never offloads to the CPU: the flags are always set and a profile cannot change them.
VLLM_NO_OFFLOAD_FLAGS = ("--cpu-offload-gb", "0", "--swap-space", "0")
VLLM_FORBIDDEN_ARGUMENTS = frozenset({"cpu_offload_gb", "swap_space"})
_SAFE_VALUE = re.compile(r"^[A-Za-z0-9_.\-]{1,64}$")
_MODEL_NAME = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.:/\-@]{0,199}$")
_PATH_START = re.compile(r"^(/|\./|\.\./|~|[A-Za-z]:[\\/]|\\\\)")


class AllocationRefusedError(Exception):
    """The model comes from a source that is not allowed, or its name or arguments are not valid."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def parse_sources(value: Optional[str]) -> tuple[str, ...]:
    """Allowed sources from ``PLEIADES_MODEL_SOURCES``. Unset means the default, an empty value means none."""
    if value is None:
        return DEFAULT_SOURCES
    return tuple(dict.fromkeys(_canonical(s) for s in value.split(",") if s.strip()))


def _canonical(host: str) -> str:
    host = host.strip().lower()
    return SOURCE_ALIASES.get(host, host)


def model_source(model: str, runtime: str) -> str:
    """The source a model would be downloaded from: a host name, or ``local`` for a path."""
    if _PATH_START.match(model):
        return LOCAL_SOURCE
    first, _, rest = model.partition("/")
    if rest and ("." in first or ":" in first):
        return _canonical(first)
    return "ollama.com" if runtime == "ollama" else "huggingface.co"


def check_source(model: str, runtime: str, sources: tuple[str, ...]) -> None:
    if not _PATH_START.match(model) and not _MODEL_NAME.match(model):
        raise AllocationRefusedError("model_name_invalid")
    if runtime == "ollama" and _PATH_START.match(model):
        raise AllocationRefusedError("model_source_not_allowed")
    if model_source(model, runtime) not in sources:
        raise AllocationRefusedError("model_source_not_allowed")


def vllm_flags(arguments: Mapping[str, Any]) -> list[str]:
    """``--flag value`` pairs for the accepted arguments. Anything else raises ``AllocationRefusedError``."""
    flags: list[str] = []
    for key in sorted(arguments):
        if key in VLLM_FORBIDDEN_ARGUMENTS:
            raise AllocationRefusedError("vllm_argument_not_allowed")
        kind = VLLM_ARGUMENTS.get(key)
        value = arguments[key]
        if kind is None:
            raise AllocationRefusedError("vllm_argument_not_allowed")
        flag = "--" + key.replace("_", "-")
        if kind is bool:
            if not isinstance(value, bool):
                raise AllocationRefusedError("vllm_argument_invalid")
            if value:
                flags.append(flag)
        elif kind is str:
            if not isinstance(value, str) or not _SAFE_VALUE.match(value):
                raise AllocationRefusedError("vllm_argument_invalid")
            flags += [flag, value]
        else:
            if isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0 or (kind is int and value != int(value)):
                raise AllocationRefusedError("vllm_argument_invalid")
            flags += [flag, str(int(value) if kind is int else float(value))]
    return flags + list(VLLM_NO_OFFLOAD_FLAGS)


def _free_port() -> int:
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def parse_command(value: Optional[str]) -> list[str]:
    return shlex.split(value, posix=os.name != "nt") if value and value.strip() else ["vllm"]


CLOUD_SUFFIXES = (":cloud", "-cloud")
CLOUD_MODEL_CODE = "cloud_model"


async def _ollama_tags(base_url: str) -> list[dict[str, Any]]:
    async with httpx.AsyncClient(timeout=10, trust_env=False) as client:
        res = await client.get(f"{base_url.rstrip('/')}/api/tags")
        res.raise_for_status()
    return [m for m in res.json().get("models", []) if isinstance(m, dict) and isinstance(m.get("name"), str)]


def cloud_names(entries: list[dict[str, Any]]) -> frozenset[str]:
    """Names of the ``/api/tags`` entries that run on a remote service (``remote_host`` or ``remote_model`` set)."""
    return frozenset(m["name"] for m in entries if m.get("remote_host") or m.get("remote_model"))


def _same_model(name: str, installed: Any) -> bool:
    return name in installed or (":" not in name and f"{name}:latest" in installed)


def is_cloud_model(name: str, cloud_models: Any = frozenset()) -> bool:
    """A Cloud_Model: the name ends in ``:cloud`` or ``-cloud``, or Ollama reports it as remote."""
    lowered = name.strip().lower()
    return lowered.endswith(CLOUD_SUFFIXES) or _same_model(name, cloud_models)


async def ollama_installed(base_url: str) -> list[str]:
    return [m["name"] for m in await _ollama_tags(base_url)]


async def refuse_cloud_model(base_url: str, model: str) -> None:
    """Raise ``AllocationRefusedError("cloud_model")`` when ``model`` is a Cloud_Model (suffix or ``/api/tags``)."""
    if is_cloud_model(model) or is_cloud_model(model, cloud_names(await _ollama_tags(base_url))):
        raise AllocationRefusedError(CLOUD_MODEL_CODE)


async def pull_ollama_model(base_url: str, model: str, timeout: float = PULL_TIMEOUT_SECONDS) -> None:
    """Pull one model through the local Ollama. Skipped when it is installed. The server's pull stream is read to its end.

    A Cloud_Model is never pulled: ``AllocationRefusedError("cloud_model")`` is raised before any change.
    """
    entries = await _ollama_tags(base_url)
    if is_cloud_model(model, cloud_names(entries)):
        raise AllocationRefusedError(CLOUD_MODEL_CODE)
    if _same_model(model, [m["name"] for m in entries]):
        return
    logger.info("pulling model %s", model)
    async with httpx.AsyncClient(timeout=httpx.Timeout(timeout, connect=5), trust_env=False) as client:
        async with client.stream("POST", f"{base_url.rstrip('/')}/api/pull", json={"model": model, "stream": True}) as res:
            if res.status_code >= 400:
                raise RuntimeError(f"pull_http_{res.status_code}")
            async for line in res.aiter_lines():
                if not line.strip():
                    continue
                try:
                    data = json.loads(line)
                except ValueError:
                    continue
                if data.get("error"):
                    raise RuntimeError("pull_failed")


async def install_through_contract(adapter: Any, model: str, artifact: Any = None) -> None:
    """Install ``model`` with the runtime adapter's ``install_model`` (Requirement 1.5). The Worker never calls a runtime's API for it.

    ``artifact`` is the revision, hash and size the Gateway resolved (GGUF models only). Raises what the adapter raises.
    """
    install = getattr(adapter, "install_model", None)
    capabilities = getattr(adapter, "capabilities", None)
    if install is None or (capabilities is not None and "install_model" not in capabilities()):
        raise RuntimeError("pull_unsupported")
    await install(model, artifact=artifact)


@dataclass
class _Process:
    popen: subprocess.Popen
    port: int


@dataclass
class VllmProcesses:
    """The ``vllm serve`` processes this worker started."""

    adapter: VllmRuntime
    command: list[str] = field(default_factory=lambda: ["vllm"])
    start_timeout: float = DEFAULT_VLLM_START_TIMEOUT
    _processes: dict[str, _Process] = field(default_factory=dict)

    def available(self) -> bool:
        return bool(shutil.which(self.command[0]) or os.path.isfile(self.command[0]))

    def running(self) -> list[str]:
        return sorted(m for m, p in self._processes.items() if p.popen.poll() is None)

    async def start(self, model: str, arguments: Mapping[str, Any]) -> None:
        if model in self._processes and self._processes[model].popen.poll() is None:
            return
        flags = vllm_flags(arguments)  # validated before anything starts
        if not self.available():
            raise RuntimeError("vllm_not_installed")
        port, key = _free_port(), secrets.token_urlsafe(32)
        argv = [*self.command, "serve", model, "--host", "127.0.0.1", "--port", str(port), "--api-key", key, *flags]
        logger.info("starting vllm for %s on port %d", model, port)
        popen = subprocess.Popen(argv, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, creationflags=NO_WINDOW)
        self._processes[model] = _Process(popen, port)
        url = f"http://127.0.0.1:{port}"
        deadline = time.monotonic() + self.start_timeout
        async with httpx.AsyncClient(timeout=3, trust_env=False) as client:
            while time.monotonic() < deadline:
                if popen.poll() is not None:
                    self._processes.pop(model, None)
                    raise RuntimeError("vllm_exited")
                try:
                    res = await client.get(f"{url}/v1/models", headers={"Authorization": f"Bearer {key}"})
                    if res.status_code == 200:
                        self.adapter.set_managed(model, url, key)
                        return
                except httpx.HTTPError:
                    pass
                await asyncio.sleep(1.0)
        await self.stop(model)
        raise RuntimeError("vllm_start_timeout")

    async def stop(self, model: str) -> None:
        self.adapter.drop_managed(model)
        process = self._processes.pop(model, None)
        if process is None or process.popen.poll() is not None:
            return
        process.popen.terminate()
        try:
            await asyncio.wait_for(asyncio.to_thread(process.popen.wait), 30)
        except asyncio.TimeoutError:
            process.popen.kill()
            await asyncio.to_thread(process.popen.wait)

    async def stop_all(self) -> None:
        for model in list(self._processes):
            await self.stop(model)
