import asyncio
import json
import time
from collections.abc import AsyncIterator
from typing import Any

import httpx

from .base import (
    OUT_OF_MEMORY,
    Chunk,
    GenParams,
    GenResult,
    ModelEntry,
    ModelMemory,
    RuntimeHealth,
    RuntimeInfo,
    RuntimeStreamError,
    StreamEvent,
    is_out_of_memory,
)
from cli.security import validate_runtime_security
from cli.vram_policy import may_unload_foreign


GPU_LAYERS = 999
_CONTEXT_MARKERS = ("context length", "context window", "context size")


def _in_event_loop() -> bool:
    try:
        asyncio.get_running_loop()
    except RuntimeError:
        return False
    return True


def _is_context_exceeded(body: str) -> bool:
    lowered = body.lower()
    return any(marker in lowered for marker in _CONTEXT_MARKERS)


def _arguments(value) -> dict:
    """OpenAI sends tool-call arguments as a JSON string; Ollama wants an object."""
    if isinstance(value, dict):
        return value
    try:
        parsed = json.loads(value) if isinstance(value, str) and value else {}
    except ValueError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


def to_ollama_messages(messages: list[dict]) -> list[dict]:
    """OpenAI-style messages to ``/api/chat`` messages: tool-call arguments become objects, tool results carry ``tool_name``."""
    names: dict[str, str] = {}
    out = []
    for message in messages:
        message = dict(message)
        calls = message.get("tool_calls")
        if isinstance(calls, list) and calls:
            converted = []
            for call in calls:
                function = dict((call or {}).get("function") or {})
                function["arguments"] = _arguments(function.get("arguments"))
                if isinstance(call, dict) and call.get("id") and function.get("name"):
                    names[str(call["id"])] = str(function["name"])
                converted.append({"function": function})
            message["tool_calls"] = converted
        if message.get("role") == "tool":
            name = message.pop("name", None) or names.get(str(message.get("tool_call_id")))
            message.pop("tool_call_id", None)
            if name:
                message["tool_name"] = name
        out.append(message)
    return out


class OllamaRuntime:
    name = "ollama"
    managed = False  # a detected runtime: the Owner's Ollama server, never started or stopped by the Worker

    def __init__(
        self,
        base_url: str = "http://127.0.0.1:11434",
        timeout: int = 120,
        owner_unload_enabled: bool = False,
        owner_idle_limit_seconds: float = 0.0,
    ):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.owner_unload_enabled = owner_unload_enabled  # the Owner allows unloading models the Worker did not load
        self.owner_idle_limit_seconds = owner_idle_limit_seconds
        self.own_loaded: set[str] = set()  # models this Worker loaded
        self._seen: dict[str, tuple[str, float]] = {}  # foreign model -> (expires_at, monotonic time it last changed)
        self.model_sizes: dict[str, int] = {}  # model name -> size on disk in bytes, from the last list_models()
        self.cloud_models: frozenset[str] = frozenset()  # models served by a remote host (remote_host / remote_model), from the last list_models()

    def health_check(self) -> RuntimeHealth:
        report = validate_runtime_security("ollama", self.base_url, timeout=5)
        return RuntimeHealth(ok=report["safe_to_use"], detail="ok" if report["safe_to_use"] else ",".join(report["warnings"]))

    def list_models(self) -> list[str]:
        with httpx.Client(timeout=5, trust_env=False) as client:
            res = client.get(f"{self.base_url}/api/tags")
            res.raise_for_status()
        models = res.json().get("models", [])
        self.model_sizes = {m["name"]: int(m.get("size") or 0) for m in models}
        self.cloud_models = frozenset(m["name"] for m in models if m.get("remote_host") or m.get("remote_model"))
        return [m["name"] for m in models]

    def loaded(self) -> list[dict]:
        """Models in memory now, from ``/api/ps``: ``{"name", "size", "size_vram"}`` in bytes. Raises when Ollama fails."""
        with httpx.Client(timeout=5, trust_env=False) as client:
            res = client.get(f"{self.base_url}/api/ps")
            res.raise_for_status()
        return [
            {"name": m["name"], "size": int(m.get("size") or 0), "size_vram": int(m.get("size_vram") or 0)}
            for m in res.json().get("models", [])
        ]

    def ps(self) -> list[dict]:
        """Like ``loaded`` with ``expires_at`` (text) added. The Owner-use tracker reads it to see a refreshed keep-alive."""
        with httpx.Client(timeout=5, trust_env=False) as client:
            res = client.get(f"{self.base_url}/api/ps")
            res.raise_for_status()
        return [
            {
                "name": m["name"],
                "size": int(m.get("size") or 0),
                "size_vram": int(m.get("size_vram") or 0),
                "expires_at": str(m.get("expires_at") or ""),
            }
            for m in res.json().get("models", [])
        ]

    def _load_sync(self, model: str) -> None:
        with httpx.Client(timeout=self.timeout * 5, trust_env=False) as client:
            res = client.post(f"{self.base_url}/api/generate", json={"model": model, "options": {"num_gpu": GPU_LAYERS}})
            res.raise_for_status()
        self.own_loaded.add(model)

    def _unload_sync(self, model: str) -> None:
        with httpx.Client(timeout=30, trust_env=False) as client:
            res = client.post(f"{self.base_url}/api/generate", json={"model": model, "keep_alive": 0})
            res.raise_for_status()
        self.own_loaded.discard(model)
        self._seen.pop(model, None)

    def _observe(self, ps_models: list[dict]) -> None:
        """Track how long each foreign model has gone without a refreshed keep-alive (its idle time)."""
        now = time.monotonic()
        current = {str(m["name"]): str(m.get("expires_at") or "") for m in ps_models}
        for name, expires in current.items():
            if name in self.own_loaded:
                continue
            previous = self._seen.get(name)
            if previous is None or previous[0] != expires:
                self._seen[name] = (expires, now)
        for name in [n for n in self._seen if n not in current]:
            del self._seen[name]

    def adopt(self, models) -> None:
        """Count ``models`` as loaded by the Worker: allocated models that were already resident when the Worker started."""
        self.own_loaded.update(str(m) for m in models)

    def foreign_idle_seconds(self, model: str) -> float:
        seen = self._seen.get(model)
        return 0.0 if seen is None else max(0.0, time.monotonic() - seen[1])

    def load(self, model: str, plan: Any = None):
        """Load ``model`` with a request that has no prompt. It sends no ``keep_alive``, so ``OLLAMA_KEEP_ALIVE`` decides how long it stays.

        Awaited from the event loop it is the async contract method (``plan`` is not used). Called from a plain thread
        (``asyncio.to_thread``) or synchronously it runs at once. The dual form lasts until the agent moves to the contract.
        """
        if _in_event_loop():
            return asyncio.to_thread(self._load_sync, model)
        self._load_sync(model)
        return None

    def unload(self, model: str):
        """Free the memory of ``model`` right away (``keep_alive`` 0). Raises when Ollama fails.

        Awaited from the event loop it refuses a model the Worker did not load (``PermissionError``) unless the Owner
        enabled unloading and the model has been idle long enough (``may_unload_foreign``). Called from a plain thread
        or synchronously it unloads without that check, because the caller (the agent's own policy) already decided.
        """
        if _in_event_loop():
            return self._unload_guarded(model)
        self._unload_sync(model)
        return None

    async def _unload_guarded(self, model: str) -> None:
        if model not in self.own_loaded:
            try:
                self._observe(await asyncio.to_thread(self.ps))
            except (httpx.HTTPError, ValueError, KeyError):
                pass
            if not may_unload_foreign(
                model, self.own_loaded, self.owner_unload_enabled, self.foreign_idle_seconds(model), self.owner_idle_limit_seconds
            ):
                raise PermissionError("foreign_model_unload_not_allowed")
        await asyncio.to_thread(self._unload_sync, model)

    # -- RuntimeAdapter contract --

    async def discover(self) -> RuntimeInfo | None:
        """``None`` when Ollama does not answer. The version comes from ``/api/version``."""
        try:
            await asyncio.to_thread(self.list_models)
        except (httpx.HTTPError, ValueError, KeyError, TypeError):
            return None
        version = ""
        try:
            def fetch() -> str:
                with httpx.Client(timeout=5, trust_env=False) as client:
                    res = client.get(f"{self.base_url}/api/version")
                    res.raise_for_status()
                return str(res.json().get("version") or "")

            version = await asyncio.to_thread(fetch)
        except (httpx.HTTPError, ValueError, AttributeError):
            pass
        return RuntimeInfo(name=self.name, version=version, managed=self.managed)

    def _read_ps(self) -> list[dict]:
        with httpx.Client(timeout=5, trust_env=False) as client:
            res = client.get(f"{self.base_url}/api/ps")
            res.raise_for_status()
        return [
            {
                "name": str(m["name"]),
                "size": int(m.get("size") or 0),
                "size_vram": int(m.get("size_vram") or 0),
                "context": int(m["context_length"]) if m.get("context_length") else None,
            }
            for m in res.json().get("models", [])
        ]

    async def catalog(self) -> list[ModelEntry]:
        """Installed models from ``/api/tags``, marked loaded with their memory when ``/api/ps`` lists them."""
        names = await asyncio.to_thread(self.list_models)
        running = {m["name"]: m for m in await asyncio.to_thread(self._read_ps)}
        entries = []
        for name in names:
            live = running.get(name)
            memory = None
            if live is not None:
                memory = ModelMemory(vram_bytes=live["size_vram"], offloaded_bytes=max(0, live["size"] - live["size_vram"]))
            entries.append(
                ModelEntry(
                    name=name,
                    installed=True,
                    loaded=live is not None,
                    context=live["context"] if live else None,
                    size_bytes=self.model_sizes.get(name, 0),
                    memory=memory,
                )
            )
        return entries

    async def memory(self) -> dict[str, ModelMemory]:
        """Loaded models only, from ``/api/ps``."""
        return {
            m["name"]: ModelMemory(vram_bytes=m["size_vram"], offloaded_bytes=max(0, m["size"] - m["size_vram"]))
            for m in await asyncio.to_thread(self._read_ps)
        }

    async def stream_chat(self, request: Any) -> AsyncIterator[Chunk]:
        """``request`` has ``model``, ``messages``, and optionally ``params`` (dict), ``timeout`` and ``prefix``."""
        get = request.get if isinstance(request, dict) else lambda k, d=None: getattr(request, k, d)
        extra = {"prefix": get("prefix", "") or ""}
        if get("timeout") is not None:
            extra["timeout"] = get("timeout")
        async for event in self.astream_chat(get("model"), get("messages"), get("params") or {}, **extra):
            yield Chunk(content=event.delta, reasoning=event.reasoning_delta, finish_reason=event.finish_reason, usage=event.usage, tool_calls=event.tool_calls)

    def capabilities(self) -> frozenset[str]:
        return frozenset({"chat", "stream", "reasoning", "tools", "continue_final_message", "install_model", "vram_report"})

    async def install_model(self, model: str, *, artifact: Any = None, progress: Any = None) -> None:
        """Pull ``model`` through this Ollama (the ``install_model`` capability). Skipped when it is installed.

        Raises ``AllocationRefusedError("cloud_model")`` for a Cloud_Model. ``artifact`` does not apply to Ollama.
        """
        from cli.allocation import pull_ollama_model  # noqa: PLC0415 - late: cli.allocation imports the runtimes

        await pull_ollama_model(self.base_url, model)

    def generate(self, model: str, messages: list[dict[str, str]], params: GenParams) -> GenResult:
        with httpx.Client(timeout=params.timeout_seconds or self.timeout, trust_env=False) as client:
            res = client.post(
                f"{self.base_url}/api/chat",
                json={"model": model, "messages": messages, "stream": False, "options": {"num_gpu": GPU_LAYERS}},
            )
            res.raise_for_status()
        data = res.json()
        return GenResult(text=data.get("message", {}).get("content", data.get("response", "")), raw=data)

    async def astream_chat(self, model: str, messages: list[dict], params: dict, timeout: float = 600, prefix: str = ""):
        """Yield ``StreamEvent`` from ``/api/chat``. Cancelling the task closes the connection.

        ``prefix`` is the answer an interrupted job already produced. Ollama continues a conversation that ends with an
        assistant message, so the prefix is sent as that last message.
        """
        if prefix:
            messages = [*messages, {"role": "assistant", "content": prefix}]
        options = {k: params[k] for k in ("temperature", "top_p", "seed", "stop", "presence_penalty", "frequency_penalty") if params.get(k) is not None}
        if params.get("max_tokens") is not None:
            options["num_predict"] = params["max_tokens"]
        options["num_gpu"] = GPU_LAYERS  # every layer on the GPU, never the CPU
        body = {"model": model, "messages": to_ollama_messages(messages), "stream": True, "options": options}
        if params.get("tools"):
            body["tools"] = params["tools"]
        tool_count = 0
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(timeout, connect=5), trust_env=False) as client:
                async with client.stream("POST", f"{self.base_url}/api/chat", json=body) as res:
                    if res.status_code >= 400:
                        if is_out_of_memory((await res.aread()).decode("utf-8", "replace")):
                            raise RuntimeStreamError(OUT_OF_MEMORY, False)
                        raise RuntimeStreamError(f"runtime_http_{res.status_code}", res.status_code >= 500)
                    async for line in res.aiter_lines():
                        if not line.strip():
                            continue
                        try:
                            data = json.loads(line)
                        except ValueError:
                            raise RuntimeStreamError("runtime_invalid_response") from None
                        if data.get("error"):
                            if is_out_of_memory(str(data["error"])):
                                raise RuntimeStreamError(OUT_OF_MEMORY, False)
                            if _is_context_exceeded(str(data["error"])):
                                raise RuntimeStreamError("runtime_context_exceeded", False)
                            raise RuntimeStreamError("runtime_error")
                        message = data.get("message") or {}
                        event = StreamEvent(delta=message.get("content") or "", reasoning_delta=message.get("thinking") or "")
                        for call in message.get("tool_calls") or []:
                            function = (call or {}).get("function") or {}
                            event.tool_calls.append(
                                {
                                    "index": tool_count,
                                    "id": f"call_{tool_count}",
                                    "type": "function",
                                    "function": {"name": str(function.get("name") or ""), "arguments": json.dumps(function.get("arguments") or {})},
                                }
                            )
                            tool_count += 1
                        if data.get("done"):
                            event.finish_reason = "tool_calls" if tool_count else ("length" if data.get("done_reason") == "length" else "stop")
                            event.usage = {
                                "prompt_tokens": int(data.get("prompt_eval_count") or 0),
                                "completion_tokens": int(data.get("eval_count") or 0),
                            }
                        yield event
        except httpx.TimeoutException:
            raise RuntimeStreamError("runtime_timeout") from None
        except httpx.HTTPError:
            raise RuntimeStreamError("runtime_unavailable") from None
