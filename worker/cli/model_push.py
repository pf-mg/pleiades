"""Model push and removal, asked by the Gateway (Admin) and run on the local Ollama.

* ``model_push``: the agent repeats the Reference_Format, cloud, source and disk checks, then streams ``/api/pull``
  and reports the bytes done and total at most once per second. A download that reports no progress for 5 minutes
  fails with ``stalled``, one that lasts 4 hours fails with ``timeout``. ``model_push_cancel`` stops it.
* ``model_remove``: refuses a model that is allocated (``model_allocated``) or used by a job (``model_busy``),
  unloads it when it is in GPU memory, then deletes it. Only models Ollama lists are deleted.
* A push and the pull of an Allocation share one lock (``Agent._pull_lock``), so a worker never runs two
  downloads at the same time. Jobs keep running while a push downloads.

* A Hugging Face GGUF reference (``hf.co/<owner>/<repo>:<file-or-quant>``) goes to the llama.cpp adapter, not to Ollama.
  The Gateway sends the approved revision with the SHA-256 and the size it resolved (the ``artifact`` of the message).
  The adapter downloads the file itself (``runtimes.model_fetch``), verifies it and installs it. Progress and results
  use the same messages as an Ollama push. Removal deletes the files.

Nothing here logs prompts or answers. Only model names, host names and error codes are logged.
"""
from __future__ import annotations

import asyncio
import json
import logging
import re
import time
from typing import Any, Awaitable, Callable, Mapping, Optional

import httpx

from runtimes.llamacpp_args import InvalidOptions
from runtimes.llamacpp_install import InstallError
from runtimes.model_fetch import FetchError, HfArtifact

from .allocation import cloud_names, is_cloud_model
from .system_info import disk_free_bytes

logger = logging.getLogger("pleiades.worker")

PROGRESS_INTERVAL_SECONDS = 1.0
STALL_SECONDS = 5 * 60.0
TIMEOUT_SECONDS = 4 * 3600.0
# The agent does not know the Gateway's Storage_Reserve. It keeps this much free on its own, besides what is left to download.
DEFAULT_DISK_FLOOR_BYTES = 1024**3
MAX_INSTALLED = 500  # the Gateway refuses a longer Installed_Inventory
MAX_NAME = 200

# Codes (language-neutral, the same names as the Gateway).
INVALID_MODEL_REFERENCE = "invalid_model_reference"
CLOUD_MODEL = "cloud_model"
MODEL_SOURCE_NOT_ALLOWED = "model_source_not_allowed"
DISK_UNKNOWN = "disk_unknown"
INSUFFICIENT_DISK = "insufficient_disk"
MODEL_BUSY = "model_busy"
MODEL_ALLOCATED = "model_allocated"
PUSH_IN_PROGRESS = "push_in_progress"
STALLED = "stalled"
TIMEOUT = "timeout"
MODEL_NOT_FOUND = "model_not_found"
PULL_FAILED = "pull_failed"
RUNTIME_UNAVAILABLE = "runtime_unavailable"
RUNTIME_NOT_SUPPORTED = "runtime_not_supported"  # no installed runtime can install this kind of reference
REMOVE_FAILED = "remove_failed"
ARTIFACT_REQUIRED = "artifact_required"  # a GGUF push without the revision, hash and size the Gateway resolves

_SEGMENT = r"[a-z0-9][a-z0-9._-]*"
_TAG = r"[A-Za-z0-9][A-Za-z0-9._-]*"
_REFERENCE = re.compile(rf"(?:(?P<namespace>{_SEGMENT})/)?(?P<name>{_SEGMENT})(?::(?P<tag>{_TAG}))?")
_HOST = re.compile(r"^[A-Za-z0-9]([A-Za-z0-9.-]{0,251}[A-Za-z0-9])?(:[0-9]{1,5})?$")


class PushFailed(Exception):
    """The push ends as ``failed`` with this code."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def valid_reference(raw: Any) -> bool:
    """The Reference_Format: ``[namespace/]name[:tag]``, at most 200 characters, no host, scheme, ``..``, ``@`` or digest."""
    return isinstance(raw, str) and 0 < len(raw) <= MAX_NAME and ".." not in raw and _REFERENCE.fullmatch(raw) is not None


PUSH_RUNTIMES = {"ollama": ("ollama",), "gguf": ("llamacpp", "vllm"), "huggingface": ("llamacpp", "vllm")}
INSTALL_CAPABILITY = "install_model"  # a runtime adapter that lists it can install models


def reference_kind(raw: Any) -> str:
    """``ollama``, ``gguf`` (a file name) or ``huggingface`` (``hf.co/...``). The Gateway picks the runtime by the same kinds."""
    text = raw if isinstance(raw, str) else ""
    if text.lower().startswith("hf.co/"):
        return "huggingface"
    if text.lower().endswith(".gguf"):
        return "gguf"
    return "ollama"


def push_refusal(model: Any, installable: Any) -> Optional[str]:
    """``runtime_not_supported`` when none of the runtimes for the kind of ``model`` is in ``installable`` (names of runtimes that can install models)."""
    wanted = PUSH_RUNTIMES[reference_kind(model)]
    return None if any(name in installable for name in wanted) else RUNTIME_NOT_SUPPORTED


def reference_matches(model: str, artifact: HfArtifact) -> bool:
    """A ``hf.co/<owner>/<repo>[:selector]`` reference names the repository of its artifact. A bare GGUF file name has no repository."""
    if reference_kind(model) != "huggingface":
        return True
    parts = model[len("hf.co/"):].split(":", 1)[0].split("/")
    return len(parts) == 2 and (parts[0].lower(), parts[1].lower()) == (artifact.owner.lower(), artifact.repo.lower())


def valid_mirror(raw: Any) -> bool:
    """A Registry_Mirror is a host name with an optional port: no scheme, user information or path."""
    return isinstance(raw, str) and _HOST.match(raw) is not None


def mirror_reference(model: str, mirror: str) -> str:
    """The name Ollama pulls from ``mirror``: ``host/namespace/name:tag``. A bare name lives in ``library``."""
    return f"{mirror}/{model}" if "/" in model else f"{mirror}/library/{model}"


def find_installed(model: str, names: Any) -> Optional[str]:
    """The name Ollama lists for ``model`` (``name`` is listed as ``name:latest``), or ``None``."""
    for name in names:
        if name == model or (":" not in model and name == f"{model}:latest") or (model.endswith(":latest") and name == model[:-7]):
            return name
    return None


def installed_inventory(entries: list[Mapping[str, Any]]) -> list[dict[str, Any]]:
    """The Installed_Inventory of ``hello`` and of the operation results: ``[{"name", "size_bytes"}]`` without cloud entries."""
    remote = cloud_names([dict(e) for e in entries])
    items: list[dict[str, Any]] = []
    for entry in entries:
        name = entry.get("name")
        if not isinstance(name, str) or not name or len(name) > MAX_NAME or is_cloud_model(name, remote):
            continue
        item: dict[str, Any] = {"name": name}
        size = entry.get("size")
        if isinstance(size, int) and not isinstance(size, bool) and size >= 0:
            item["size_bytes"] = size
        items.append(item)
    return items[:MAX_INSTALLED]


def pull_progress(layers: dict[str, tuple[int, int]], data: Mapping[str, Any]) -> tuple[int, int]:
    """Fold one ``/api/pull`` line into the per-layer figures and return the ``(bytes_done, bytes_total)`` of the model."""
    digest, total, done = data.get("digest"), data.get("total"), data.get("completed")
    if isinstance(digest, str) and isinstance(total, int) and not isinstance(total, bool) and total > 0:
        done = done if isinstance(done, int) and not isinstance(done, bool) and done >= 0 else 0
        layers[digest] = (min(done, total), total)
    return sum(d for d, _ in layers.values()), sum(t for _, t in layers.values())


def _pull_error_code(text: str) -> str:
    lowered = text.lower()
    if "does not exist" in lowered or "not found" in lowered or "manifest unknown" in lowered:
        return MODEL_NOT_FOUND
    if "no space" in lowered or "disk full" in lowered:
        return INSUFFICIENT_DISK
    return PULL_FAILED


class ModelOperations:
    """Runs the pushes and removals of one agent. The agent builds one and calls the ``start_*``, ``cancel_push`` and ``stop`` methods.

    ``send(ws, message)`` writes to the Gateway. ``pull_lock`` is shared with the Allocation pull. ``is_busy`` and
    ``is_allocated`` answer from the agent's job and allocation state. ``on_change(ws)`` runs after a push or a
    removal ends, so the agent can refresh its runtime view and announce the models again.
    """

    def __init__(
        self,
        *,
        ollama_url: str,
        send: Callable[[Any, dict[str, Any]], Awaitable[None]],
        pull_lock: asyncio.Lock,
        is_busy: Callable[[str], bool],
        is_allocated: Callable[[str], bool],
        registry_mirror: Callable[[], Optional[str]] = lambda: None,
        on_change: Optional[Callable[[Any], Awaitable[None]]] = None,
        unload: Optional[Callable[[str], Awaitable[None]]] = None,
        is_loaded: Optional[Callable[[str], Awaitable[bool]]] = None,
        refusal_for: Optional[Callable[[str], Optional[str]]] = None,
        llama: Callable[[], Any] = lambda: None,
        disk_free: Callable[[], Optional[int]] = disk_free_bytes,
        disk_floor_bytes: int = DEFAULT_DISK_FLOOR_BYTES,
        stall_seconds: float = STALL_SECONDS,
        timeout_seconds: float = TIMEOUT_SECONDS,
        progress_interval: float = PROGRESS_INTERVAL_SECONDS,
    ) -> None:
        self._url = ollama_url.rstrip("/")
        self._send, self._lock = send, pull_lock
        self._is_busy, self._is_allocated = is_busy, is_allocated
        self._registry_mirror, self._on_change = registry_mirror, on_change
        self._unload, self._is_loaded = unload, is_loaded
        self._llama = llama  # the llama.cpp adapter when it is present: it installs and removes GGUF models
        self._llama = llama  # the llama.cpp adapter when it is present: it installs and removes GGUF models
        self._refusal_for = refusal_for  # an error code when no installed runtime can install the reference, else ``None``
        self._disk_free, self._floor = disk_free, disk_floor_bytes
        self._stall, self._timeout, self._interval = stall_seconds, timeout_seconds, progress_interval
        self._push: Optional[tuple[str, asyncio.Task]] = None  # (model, task) of the Active_Push
        self._cancelling = False
        self._removing: set[str] = set()
        self._tasks: set[asyncio.Task] = set()

    # -- public ------------------------------------------------------------------------
    def removing(self, model: str) -> bool:
        """A removal of ``model`` is running: the agent takes no job for it."""
        return find_installed(model, self._removing) is not None or model in self._removing

    def pushing(self) -> Optional[str]:
        return self._push[0] if self._push and not self._push[1].done() else None

    async def start_push(self, ws, message: Mapping[str, Any]) -> None:
        model = message.get("model")
        active = self.pushing()
        if active is not None:
            if isinstance(model, str) and model == active:
                return  # the Gateway sent it again: the download already runs
            await self._push_result(ws, str(model)[:MAX_NAME], "failed", PUSH_IN_PROGRESS)
            return
        task = asyncio.create_task(self._run_push(ws, message))
        self._push = (str(model), task)
        self._track(task)

    async def refuse_push(self, ws, message: Mapping[str, Any], code: str) -> None:
        """Answer a ``model_push`` with a failed result and ``code``, without starting anything."""
        model = message.get("model")
        await self._push_result(ws, (str(model) if isinstance(model, str) else "")[:MAX_NAME], "failed", code)

    async def cancel_push(self, message: Mapping[str, Any]) -> None:
        """``model_push_cancel``: stop the download. The cancelled result is sent by the push itself."""
        model = message.get("model")
        if self._push is None or self._push[0] != model or self._push[1].done():
            return
        self._cancelling = True
        self._push[1].cancel()
        await asyncio.gather(self._push[1], return_exceptions=True)

    async def start_remove(self, ws, message: Mapping[str, Any]) -> None:
        self._track(asyncio.create_task(self._run_remove(ws, message)))

    async def stop(self) -> None:
        """The connection ended: stop everything without a message. Ollama keeps the partial download for the retry."""
        tasks = list(self._tasks)
        for task in tasks:
            task.cancel()
        await asyncio.gather(*tasks, return_exceptions=True)
        self._push, self._cancelling = None, False

    def _track(self, task: asyncio.Task) -> None:
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    # -- push --------------------------------------------------------------------------
    async def _run_push(self, ws, message: Mapping[str, Any]) -> None:
        model = message.get("model") if isinstance(message.get("model"), str) else ""
        try:
            try:
                settings = {k: message[k] for k in ("llamacpp_build", "llamacpp_options") if k in message}
                await self._pull(ws, model, message.get("mirror"), message.get("artifact"), settings)
            except PushFailed as exc:
                logger.warning("push of %s failed: %s", model[:MAX_NAME], exc.code)
                await self._finish_push(ws, model, "failed", exc.code)
            except asyncio.CancelledError:
                if not self._cancelling:
                    raise  # the connection ended: no message
                logger.info("push of %s cancelled", model)
                await self._finish_push(ws, model, "cancelled")
            except httpx.HTTPError:
                await self._finish_push(ws, model, "failed", RUNTIME_UNAVAILABLE)
            except Exception:  # noqa: BLE001 - a failed push must not stop the worker
                logger.exception("push failed")
                await self._finish_push(ws, model, "failed", PULL_FAILED)
        finally:
            self._cancelling = False
            self._push = None

    async def _pull(self, ws, model: str, mirror: Any, artifact: Any = None, settings: Any = None) -> None:
        # The runtime check, the Reference_Format, cloud, source and disk checks are repeated here, whatever the Gateway checked.
        refusal = self._refusal_for(model) if self._refusal_for is not None else None
        if refusal is not None:
            raise PushFailed(refusal)
        if reference_kind(model) != "ollama":
            await self._pull_artifact(ws, model, artifact, settings)
            return
        if not valid_reference(model):
            raise PushFailed(INVALID_MODEL_REFERENCE)
        if is_cloud_model(model):
            raise PushFailed(CLOUD_MODEL)
        host = self._source(mirror)
        entries = await self._tags()
        if is_cloud_model(model, cloud_names(entries)):
            raise PushFailed(CLOUD_MODEL)
        listed = find_installed(model, [e["name"] for e in entries])
        if listed is not None:
            await self._finish_push(ws, model, "completed", size_of=listed)  # for example a push sent again after it ended
            return
        self._check_disk(0)
        async with self._lock:  # one download at a time: a push and an Allocation pull never run together
            await self._pull_locked(ws, model, host)

    async def _pull_artifact(self, ws, model: str, raw: Any, settings: Any = None) -> None:
        """A GGUF push: the llama.cpp adapter downloads, hashes and installs the file. Only the Gateway\x27s hash is trusted."""
        adapter = self._llama()
        if adapter is None or not hasattr(adapter, "install_model"):
            raise PushFailed(RUNTIME_NOT_SUPPORTED)
        if raw is None:
            raise PushFailed(ARTIFACT_REQUIRED)
        try:
            artifact = HfArtifact.from_wire(raw)
        except FetchError as exc:
            raise PushFailed(exc.code) from None
        if not reference_matches(model, artifact):
            raise PushFailed(INVALID_MODEL_REFERENCE)
        if settings:  # the build and server defaults of the profile: checked here, and the named build is installed on demand
            try:
                adapter.set_profile(model, settings.get("llamacpp_build"), settings.get("llamacpp_options"))
                await adapter.ensure_build(settings.get("llamacpp_build"))
            except (InvalidOptions, InstallError) as exc:
                raise PushFailed(exc.code) from None
        if adapter.is_installed(model, artifact):
            await self._finish_push(ws, model, "completed", size_of=model)
            return
        state = {"done": 0, "total": artifact.size}

        def progress(done: int, total: int) -> None:
            state["done"], state["total"] = done, total

        async with self._lock:  # one download at a time, like an Ollama push
            logger.info("push: downloading %s at revision %s", model, artifact.revision[:12])
            task = asyncio.ensure_future(adapter.install_model(model, artifact=artifact, progress=progress))
            start = time.monotonic()
            last = -1
            try:
                while not task.done():
                    await asyncio.wait({task}, timeout=self._interval)
                    if state["done"] != last:
                        last = state["done"]
                        await self._send(ws, {"type": "model_push_progress", "model": model, "bytes_done": last, "bytes_total": state["total"]})
                    if not task.done() and time.monotonic() - start > self._timeout:
                        raise PushFailed(TIMEOUT)
                await task
            except FetchError as exc:
                raise PushFailed(exc.code) from None
            finally:
                if not task.done():
                    task.cancel()
                    await asyncio.gather(task, return_exceptions=True)
        await self._finish_push(ws, model, "completed", size_of=model)

    def _source(self, mirror: Any) -> Optional[str]:
        """The host to download from: ``None`` for ``ollama.com``, else the Registry_Mirror the Gateway announced."""
        announced = self._registry_mirror()
        if mirror is not None and (not valid_mirror(mirror) or (announced is not None and mirror != announced)):
            raise PushFailed(MODEL_SOURCE_NOT_ALLOWED)
        host = mirror if mirror is not None else announced
        if host is not None and not valid_mirror(host):
            raise PushFailed(MODEL_SOURCE_NOT_ALLOWED)
        return host

    def _check_disk(self, remaining: int) -> None:
        free = self._disk_free()
        if free is None:
            raise PushFailed(DISK_UNKNOWN)
        if remaining + self._floor > free:
            raise PushFailed(INSUFFICIENT_DISK)

    async def _pull_locked(self, ws, model: str, host: Optional[str]) -> None:
        name = mirror_reference(model, host) if host else model
        logger.info("push: pulling %s%s", model, f" from {host}" if host else "")
        layers: dict[str, tuple[int, int]] = {}
        start = last_progress = time.monotonic()
        last_sent: Optional[float] = None
        done = total = 0
        last_status = ""
        timeout = httpx.Timeout(None, connect=5)
        async with httpx.AsyncClient(timeout=timeout, trust_env=False) as client:
            async with client.stream("POST", f"{self._url}/api/pull", json={"model": name, "stream": True}) as res:
                if res.status_code >= 400:
                    raise PushFailed(MODEL_NOT_FOUND if res.status_code == 404 else f"pull_http_{res.status_code}")
                lines = res.aiter_lines().__aiter__()
                while True:
                    now = time.monotonic()
                    stall_left, total_left = last_progress + self._stall - now, start + self._timeout - now
                    if stall_left <= 0 or total_left <= 0:
                        raise PushFailed(STALLED if stall_left <= total_left else TIMEOUT)
                    try:
                        line = await asyncio.wait_for(lines.__anext__(), min(stall_left, total_left))
                    except StopAsyncIteration:
                        break
                    except asyncio.TimeoutError:
                        raise PushFailed(STALLED if stall_left <= total_left else TIMEOUT) from None
                    if not line.strip():
                        continue
                    try:
                        data = json.loads(line)
                    except ValueError:
                        continue
                    if not isinstance(data, dict):
                        continue
                    if data.get("error"):
                        raise PushFailed(_pull_error_code(str(data["error"])))
                    new_done, new_total = pull_progress(layers, data)
                    status = str(data.get("status") or "")
                    now = time.monotonic()
                    if new_done > done or new_total > total or status != last_status:
                        last_progress = now  # the download moves
                    done, total, last_status = new_done, new_total, status
                    if last_sent is None or now - last_sent >= self._interval:
                        if total:
                            self._check_disk(max(0, total - done))
                        last_sent = now
                        await self._send(ws, {"type": "model_push_progress", "model": model, "bytes_done": done, "bytes_total": total})
        entries = await self._tags()
        if find_installed(name, [e["name"] for e in entries]) is None:
            raise PushFailed(PULL_FAILED)
        if host:
            await self._alias(name, model)
        await self._finish_push(ws, model, "completed", size_of=find_installed(model, [e["name"] for e in await self._tags()]))

    async def _alias(self, source: str, target: str) -> None:
        """A mirror pull is stored under the mirror's name: copy it to the plain Model_Reference and drop the long name."""
        async with httpx.AsyncClient(timeout=30, trust_env=False) as client:
            res = await client.post(f"{self._url}/api/copy", json={"source": source, "destination": target})
            if res.status_code >= 400:
                raise PushFailed(PULL_FAILED)
            await client.request("DELETE", f"{self._url}/api/delete", json={"model": source})  # the blobs stay for the copy

    async def _finish_push(self, ws, model: str, status: str, code: Optional[str] = None, size_of: Optional[str] = None) -> None:
        entries: list[dict[str, Any]] = []
        try:
            entries = await self._tags()
        except Exception:  # noqa: BLE001 - the result still goes out, without an inventory
            pass
        entries = entries + self._gguf_entries()
        extra: dict[str, Any] = {}
        if entries:
            extra["installed"] = installed_inventory(entries)
        if status == "completed" and size_of is not None:
            size = next((e.get("size") for e in entries if e["name"] == size_of), None)
            if isinstance(size, int) and size >= 0:
                extra["size_bytes"] = size
        await self._push_result(ws, model, status, code, **extra)
        if self._on_change is not None:
            await self._on_change(ws)

    async def _push_result(self, ws, model: str, status: str, code: Optional[str] = None, **extra: Any) -> None:
        message: dict[str, Any] = {"type": "model_push_result", "model": model, "status": status, **extra}
        if code:
            message["code"] = code
        await self._send(ws, message)

    # -- removal -----------------------------------------------------------------------
    async def _run_remove(self, ws, message: Mapping[str, Any]) -> None:
        model = message.get("model") if isinstance(message.get("model"), str) else ""
        try:
            await self._remove(ws, model)
        except PushFailed as exc:
            logger.warning("removal of %s refused: %s", model[:MAX_NAME], exc.code)
            await self._remove_result(ws, model, "failed", exc.code)
        except asyncio.CancelledError:
            raise
        except httpx.HTTPError:
            await self._remove_result(ws, model, "failed", RUNTIME_UNAVAILABLE)
        except Exception:  # noqa: BLE001
            logger.exception("removal failed")
            await self._remove_result(ws, model, "failed", REMOVE_FAILED)

    def _gguf_entries(self) -> list[dict[str, Any]]:
        """The GGUF models the llama.cpp adapter holds, shaped like ``/api/tags`` entries."""
        adapter = self._llama()
        if adapter is None or not hasattr(adapter, "installed"):
            return []
        return [{"name": name, "size": size} for name, size in adapter.installed()]

    async def _remove_artifact(self, ws, model: str) -> None:
        """Remove a GGUF model: same refusals as an Ollama removal, then the adapter deletes the files."""
        adapter = self._llama()
        if adapter is None or not hasattr(adapter, "remove_model"):
            raise PushFailed(RUNTIME_NOT_SUPPORTED)
        if self.pushing() == model:
            raise PushFailed(PUSH_IN_PROGRESS)
        self._removing.add(model)
        try:
            if model not in [name for name, _ in adapter.installed()]:
                await self._remove_result(ws, model, "completed", installed=installed_inventory(await self._inventory()))
                return
            if self._is_allocated(model):
                raise PushFailed(MODEL_ALLOCATED)
            if self._is_busy(model):
                raise PushFailed(MODEL_BUSY)
            await adapter.remove_model(model)  # unloads the server, then deletes the file, the part file and the record
            logger.info("removed model %s", model)
            await self._remove_result(ws, model, "completed", installed=installed_inventory(await self._inventory()))
            if self._on_change is not None:
                await self._on_change(ws)
        finally:
            self._removing.discard(model)

    async def _inventory(self) -> list[dict[str, Any]]:
        try:
            tags = await self._tags()
        except Exception:  # noqa: BLE001 - Ollama may be absent
            tags = []
        return tags + self._gguf_entries()

    async def _remove(self, ws, model: str) -> None:
        if reference_kind(model) != "ollama":
            await self._remove_artifact(ws, model)
            return
        if not valid_reference(model):
            raise PushFailed(INVALID_MODEL_REFERENCE)
        pushing = self.pushing()
        if pushing is not None and (find_installed(model, [pushing]) or find_installed(pushing, [model])):
            raise PushFailed(PUSH_IN_PROGRESS)
        self._removing.add(model)
        try:
            entries = await self._tags()
            listed = find_installed(model, [e["name"] for e in entries])  # only what Ollama lists is deleted
            if listed is None:
                await self._remove_result(ws, model, "completed", installed=installed_inventory(entries))
                return
            if self._is_allocated(model) or self._is_allocated(listed):
                raise PushFailed(MODEL_ALLOCATED)
            if self._is_busy(model) or self._is_busy(listed):
                raise PushFailed(MODEL_BUSY)
            if self._is_loaded is not None and self._unload is not None and await self._is_loaded(listed):
                await self._unload(listed)
            async with httpx.AsyncClient(timeout=60, trust_env=False) as client:
                res = await client.request("DELETE", f"{self._url}/api/delete", json={"model": listed})
            if res.status_code >= 400:
                raise PushFailed(MODEL_NOT_FOUND if res.status_code == 404 else REMOVE_FAILED)
            logger.info("removed model %s", listed)
            await self._remove_result(ws, model, "completed", installed=installed_inventory(await self._tags()))
            if self._on_change is not None:
                await self._on_change(ws)
        finally:
            self._removing.discard(model)

    async def _remove_result(self, ws, model: str, status: str, code: Optional[str] = None, **extra: Any) -> None:
        message: dict[str, Any] = {"type": "model_remove_result", "model": model, "status": status, **extra}
        if code:
            message["code"] = code
        await self._send(ws, message)

    # -- ollama ------------------------------------------------------------------------
    async def _tags(self) -> list[dict[str, Any]]:
        async with httpx.AsyncClient(timeout=10, trust_env=False) as client:
            res = await client.get(f"{self._url}/api/tags")
            res.raise_for_status()
        return [m for m in res.json().get("models", []) if isinstance(m, dict) and isinstance(m.get("name"), str)]
