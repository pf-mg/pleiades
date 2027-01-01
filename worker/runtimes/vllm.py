import asyncio
import json
import logging
import os
from collections.abc import AsyncIterator
from typing import Any

import httpx

from .base import (
    OUT_OF_MEMORY,
    SAMPLING_PARAMS,
    Chunk,
    GenParams,
    GenResult,
    Message,
    ModelEntry,
    ModelMemory,
    RuntimeHealth,
    RuntimeInfo,
    RuntimeStreamError,
    StreamEvent,
    is_out_of_memory,
)

logger = logging.getLogger(__name__)

DEFAULT_VLLM_URL = "http://127.0.0.1:8001"
PROBE_TIMEOUT_SECONDS = 5


class VllmRuntimeError(Exception):
    """Sanitized vLLM failure. Never carries prompt text or the API key."""

    def __init__(self, error_type: str, reason: str = ""):
        super().__init__(reason or error_type)
        self.error_type = error_type  # runtime_timeout | runtime_unavailable
        self.reason = reason  # e.g. vllm_auth_failed, http_500, connection_error


class VllmRuntime:
    name = "vllm"
    managed = False

    def __init__(self, base_url: str | None = None, api_key: str | None = None, timeout: int = 120):
        self.base_url = (base_url or os.getenv("PLEIADES_VLLM_URL") or DEFAULT_VLLM_URL).rstrip("/")
        key = api_key if api_key is not None else os.getenv("PLEIADES_VLLM_API_KEY", "")
        self._api_key = key.strip() or None
        self.timeout = timeout
        # Processes started by the worker for an allocation: model -> (loopback URL, API key).
        self._managed: dict[str, tuple[str, str]] = {}

    def __repr__(self) -> str:
        return f"VllmRuntime(base_url={self.base_url!r})"

    def set_managed(self, model: str, url: str, api_key: str) -> None:
        self._managed[model] = (url.rstrip("/"), api_key)

    def drop_managed(self, model: str) -> None:
        self._managed.pop(model, None)

    @property
    def managed_models(self) -> list[str]:
        return sorted(self._managed)

    def _target(self, model: str | None) -> tuple[str, dict[str, str]]:
        """Base URL and headers for ``model``: its own process when the worker started one."""
        if model is not None and model in self._managed:
            url, key = self._managed[model]
            return url, {"Authorization": f"Bearer {key}"}
        return self.base_url, self._headers()

    @property
    def has_api_key(self) -> bool:
        return self._api_key is not None

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._api_key}"} if self._api_key else {}

    def _request(self, method: str, path: str, timeout: float, json: dict | None = None, model: str | None = None) -> httpx.Response:
        """Single choke point: trust_env disabled, auth header on every call, sanitized errors."""
        base, headers = self._target(model)
        try:
            with httpx.Client(timeout=timeout, trust_env=False) as client:
                res = client.request(method, f"{base}{path}", headers=headers, json=json)
        except httpx.TimeoutException:
            raise VllmRuntimeError("runtime_timeout", "timeout") from None
        except httpx.HTTPError:
            raise VllmRuntimeError("runtime_unavailable", "connection_error") from None
        if res.status_code in (401, 403):
            logger.warning("vllm runtime unavailable: vllm_auth_failed (HTTP %s)", res.status_code)
            raise VllmRuntimeError("runtime_unavailable", "vllm_auth_failed")
        if res.status_code >= 400:
            raise VllmRuntimeError("runtime_unavailable", f"http_{res.status_code}")
        return res

    def _parse_models(self, res: httpx.Response) -> list[str]:
        try:
            data = res.json().get("data", [])
            return [m["id"] for m in data if isinstance(m, dict) and "id" in m]
        except (ValueError, AttributeError, TypeError):
            raise VllmRuntimeError("runtime_unavailable", "invalid_response") from None

    def health_check(self) -> RuntimeHealth:
        try:
            self._parse_models(self._request("GET", "/v1/models", PROBE_TIMEOUT_SECONDS))
        except VllmRuntimeError as exc:
            return RuntimeHealth(ok=False, detail=exc.reason)
        return RuntimeHealth(ok=True, detail="ok")

    def list_models(self) -> list[str]:
        """Models of the configured server plus the ones whose process this worker started and that answer."""
        models: list[str] = []
        try:
            models = self._parse_models(self._request("GET", "/v1/models", PROBE_TIMEOUT_SECONDS))
        except VllmRuntimeError:
            if not self._managed:
                raise
        for name in sorted(self._managed):
            if name in models:
                continue
            try:
                self._request("GET", "/v1/models", PROBE_TIMEOUT_SECONDS, model=name)
            except VllmRuntimeError:
                continue
            models.append(name)
        return models

    def generate(self, model: str, messages: list[Message], params: GenParams) -> GenResult:
        payload: dict = {"model": model, "messages": messages, "stream": False}
        if params.temperature is not None:
            payload["temperature"] = params.temperature
        if params.max_tokens is not None:
            payload["max_tokens"] = params.max_tokens
        res = self._request("POST", "/v1/chat/completions", params.timeout_seconds or self.timeout, json=payload, model=model)
        try:
            data = res.json()
            message = data["choices"][0]["message"]
        except (ValueError, KeyError, IndexError, TypeError):
            raise VllmRuntimeError("runtime_unavailable", "invalid_response") from None
        # Reasoning models may return the chain of thought in `reasoning_content`.
        # Only `content` is the answer; reasoning stays in `raw` and is never returned as text.
        text = message.get("content") or ""
        if not text and message.get("reasoning_content"):
            logger.warning("vllm returned reasoning_content without final content (max_tokens too low?)")
        return GenResult(text=text, raw=data)

    # -- RuntimeAdapter contract. The legacy methods above and below stay as they are. --

    async def discover(self) -> RuntimeInfo | None:
        """``None`` when the server does not answer. vLLM is a detected runtime: the worker does not own its server."""
        try:
            await asyncio.to_thread(self._parse_models, self._request("GET", "/v1/models", PROBE_TIMEOUT_SECONDS))
        except VllmRuntimeError:
            return None
        version = ""
        try:
            res = await asyncio.to_thread(self._request, "GET", "/version", PROBE_TIMEOUT_SECONDS)
            version = str(res.json().get("version") or "")
        except (VllmRuntimeError, ValueError, AttributeError):
            pass
        return RuntimeInfo(name=self.name, version=version, managed=self.managed)

    async def catalog(self) -> list[ModelEntry]:
        """vLLM serves its models already loaded; it reports neither context nor size here."""
        names = await asyncio.to_thread(self.list_models)
        return [ModelEntry(name=n, installed=True, loaded=True) for n in names]

    async def load(self, model: str, plan: Any) -> None:
        """vLLM loads a model when its server starts (allocation). Loading here only checks that it is served."""
        if model not in await asyncio.to_thread(self.list_models):
            raise VllmRuntimeError("runtime_unavailable", "model_not_served")

    async def unload(self, model: str) -> None:
        """vLLM cannot unload a model in place. Only the worker's own record of a started process is dropped."""
        self.drop_managed(model)

    async def memory(self) -> dict[str, ModelMemory]:
        """vLLM does not report per-model memory."""
        return {}

    async def stream_chat(self, request: Any) -> AsyncIterator[Chunk]:
        """``request`` has ``model``, ``messages``, and optionally ``params`` (dict), ``timeout`` and ``prefix``."""
        get = request.get if isinstance(request, dict) else lambda k, d=None: getattr(request, k, d)
        extra = {"prefix": get("prefix", "") or ""}
        if get("timeout") is not None:
            extra["timeout"] = get("timeout")
        async for event in self.astream_chat(get("model"), get("messages"), get("params") or {}, **extra):
            yield Chunk(content=event.delta, reasoning=event.reasoning_delta, finish_reason=event.finish_reason, usage=event.usage, tool_calls=event.tool_calls)

    def capabilities(self) -> frozenset[str]:
        return frozenset({"chat", "stream", "reasoning", "continue_final_message"})

    async def astream_chat(self, model: str, messages: list[Message], params: dict, timeout: float = 600, prefix: str = ""):
        """Yield ``StreamEvent`` from the OpenAI-compatible stream. Cancelling the task closes the connection.

        ``prefix`` is the answer an interrupted job already produced. It is sent as the last assistant message with
        ``continue_final_message``, so the model continues that message instead of starting a new one.
        """
        body: dict = {"model": model, "messages": messages, "stream": True, "stream_options": {"include_usage": True}}
        if prefix:
            body["messages"] = [*messages, {"role": "assistant", "content": prefix}]
            body["continue_final_message"] = True
            body["add_generation_prompt"] = False
        body.update({k: params[k] for k in SAMPLING_PARAMS if params.get(k) is not None})
        usage = None
        finish = None
        base, headers = self._target(model)
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(timeout, connect=5), trust_env=False) as client:
                async with client.stream("POST", f"{base}/v1/chat/completions", headers=headers, json=body) as res:
                    if res.status_code in (401, 403):
                        raise RuntimeStreamError("vllm_auth_failed", False)
                    if res.status_code >= 400:
                        if is_out_of_memory((await res.aread()).decode("utf-8", "replace")):
                            raise RuntimeStreamError(OUT_OF_MEMORY, False)
                        raise RuntimeStreamError(f"runtime_http_{res.status_code}", res.status_code >= 500)
                    async for line in res.aiter_lines():
                        if not line.startswith("data:"):
                            continue
                        payload = line[5:].strip()
                        if payload == "[DONE]":
                            break
                        try:
                            data = json.loads(payload)
                        except ValueError:
                            raise RuntimeStreamError("runtime_invalid_response") from None
                        if data.get("usage"):
                            usage = {
                                "prompt_tokens": int(data["usage"].get("prompt_tokens") or 0),
                                "completion_tokens": int(data["usage"].get("completion_tokens") or 0),
                            }
                        for choice in data.get("choices") or []:
                            delta = choice.get("delta") or {}
                            finish = choice.get("finish_reason") or finish
                            text = delta.get("content") or ""
                            thought = delta.get("reasoning_content") or delta.get("reasoning") or ""
                            if text or thought:
                                yield StreamEvent(delta=text, reasoning_delta=thought)
        except httpx.TimeoutException:
            raise RuntimeStreamError("runtime_timeout") from None
        except httpx.HTTPError:
            raise RuntimeStreamError("runtime_unavailable") from None
        yield StreamEvent(finish_reason=finish or "stop", usage=usage or {"prompt_tokens": 0, "completion_tokens": 0})
