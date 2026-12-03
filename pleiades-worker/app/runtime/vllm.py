import logging
import os

import httpx

from .base import GenParams, GenResult, Message, RuntimeHealth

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

    def __init__(self, base_url: str | None = None, api_key: str | None = None, timeout: int = 120):
        self.base_url = (base_url or os.getenv("PLEIADES_VLLM_URL") or DEFAULT_VLLM_URL).rstrip("/")
        key = api_key if api_key is not None else os.getenv("PLEIADES_VLLM_API_KEY", "")
        self._api_key = key.strip() or None
        self.timeout = timeout

    def __repr__(self) -> str:
        return f"VllmRuntime(base_url={self.base_url!r})"

    @property
    def has_api_key(self) -> bool:
        return self._api_key is not None

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._api_key}"} if self._api_key else {}

    def _request(self, method: str, path: str, timeout: float, json: dict | None = None) -> httpx.Response:
        """Single choke point: trust_env disabled, auth header on every call, sanitized errors."""
        try:
            with httpx.Client(timeout=timeout, trust_env=False) as client:
                res = client.request(method, f"{self.base_url}{path}", headers=self._headers(), json=json)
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
        return self._parse_models(self._request("GET", "/v1/models", PROBE_TIMEOUT_SECONDS))

    def generate(self, model: str, messages: list[Message], params: GenParams) -> GenResult:
        payload: dict = {"model": model, "messages": messages, "stream": False}
        if params.temperature is not None:
            payload["temperature"] = params.temperature
        if params.max_tokens is not None:
            payload["max_tokens"] = params.max_tokens
        res = self._request("POST", "/v1/chat/completions", params.timeout_seconds or self.timeout, json=payload)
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
