"""HTTP client of an External_Backend instance (OpenAI-compatible API).

One ``BackendClient`` per Backend_Instance. The API key, when the instance has one, goes in the ``x-api-key``
header. For ``https`` the certificate is always verified against the system roots plus the Platform_CA bundle
(``PLEIADES_TRUST_BUNDLE``); verification is never turned off.
"""

from __future__ import annotations

import json
import ssl
from collections.abc import AsyncIterator, Mapping
from typing import Any, Optional

import httpx

from server.auth.key_status import trust_bundle_verify

DEFAULT_TIMEOUT = httpx.Timeout(connect=10.0, read=300.0, write=30.0, pool=10.0)
MODELS_TIMEOUT = httpx.Timeout(10.0)


class BackendError(Exception):
    """The backend answered with an error status or could not be reached."""

    def __init__(
        self,
        message: str,
        status_code: Optional[int] = None,
        *,
        timeout: bool = False,
        retry_after: Optional[int] = None,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.timeout = timeout
        self.retry_after = retry_after


class BackendClient:
    def __init__(
        self,
        base_url: str,
        api_key: Optional[str] = None,
        *,
        verify: ssl.SSLContext | bool | None = None,
        transport: Optional[httpx.AsyncBaseTransport] = None,
        timeout: httpx.Timeout = DEFAULT_TIMEOUT,
        env: Optional[Mapping[str, str]] = None,
    ) -> None:
        """``base_url`` includes the API prefix (for example ``https://host:8000/v1``)."""
        self.base_url = base_url.rstrip("/")
        headers = {"x-api-key": api_key} if api_key else {}
        if verify is None:
            verify = trust_bundle_verify(env) if self.base_url.lower().startswith("https://") else True
        self._client = httpx.AsyncClient(
            base_url=self.base_url,
            headers=headers,
            timeout=timeout,
            verify=verify,
            transport=transport,
        )

    async def aclose(self) -> None:
        await self._client.aclose()

    async def __aenter__(self) -> "BackendClient":
        return self

    async def __aexit__(self, *exc: object) -> None:
        await self.aclose()

    async def get_models(self) -> list[dict[str, Any]]:
        """The ``data`` list of ``GET /models`` (each item has ``id`` and, for vLLM, ``max_model_len``)."""
        try:
            response = await self._client.get("/models", timeout=MODELS_TIMEOUT)
        except httpx.HTTPError as exc:
            raise BackendError(f"backend unreachable: {type(exc).__name__}", timeout=isinstance(exc, httpx.TimeoutException)) from exc
        _raise_for_status(response)
        try:
            data = response.json().get("data", [])
        except (ValueError, AttributeError) as exc:
            raise BackendError("invalid /models response", response.status_code) from exc
        return [item for item in data if isinstance(item, dict)]

    async def chat(self, payload: Mapping[str, Any]) -> dict[str, Any]:
        """Non-streaming ``POST /chat/completions``."""
        body = {**payload, "stream": False}
        try:
            response = await self._client.post("/chat/completions", json=body)
        except httpx.HTTPError as exc:
            raise BackendError(f"backend unreachable: {type(exc).__name__}", timeout=isinstance(exc, httpx.TimeoutException)) from exc
        _raise_for_status(response)
        try:
            result = response.json()
        except ValueError as exc:
            raise BackendError("invalid chat response", response.status_code) from exc
        if not isinstance(result, dict):
            raise BackendError("invalid chat response", response.status_code)
        return result

    async def transcribe(self, body: bytes, content_type: str) -> dict[str, Any]:
        """``POST /audio/transcriptions`` with a ready ``multipart/form-data`` body (kept in memory, never on disk)."""
        try:
            response = await self._client.post("/audio/transcriptions", content=body, headers={"content-type": content_type})
        except httpx.HTTPError as exc:
            raise BackendError(f"backend unreachable: {type(exc).__name__}", timeout=isinstance(exc, httpx.TimeoutException)) from exc
        _raise_for_status(response)
        try:
            result = response.json()
        except ValueError as exc:
            raise BackendError("invalid transcription response", response.status_code) from exc
        if not isinstance(result, dict):
            raise BackendError("invalid transcription response", response.status_code)
        return result

    async def stream_chat(self, payload: Mapping[str, Any]) -> AsyncIterator[dict[str, Any]]:
        """Streaming ``POST /chat/completions``: yields each parsed SSE chunk until ``[DONE]``."""
        body = {**payload, "stream": True}
        try:
            async with self._client.stream("POST", "/chat/completions", json=body) as response:
                if response.status_code >= 400:
                    await response.aread()
                    _raise_for_status(response)
                async for line in response.aiter_lines():
                    if not line.startswith("data:"):
                        continue
                    data = line[5:].strip()
                    if not data:
                        continue
                    if data == "[DONE]":
                        return
                    try:
                        chunk = json.loads(data)
                    except ValueError as exc:
                        raise BackendError("invalid stream chunk", response.status_code) from exc
                    if isinstance(chunk, dict):
                        yield chunk
        except httpx.HTTPError as exc:
            raise BackendError(f"backend stream failed: {type(exc).__name__}", timeout=isinstance(exc, httpx.TimeoutException)) from exc


def _raise_for_status(response: httpx.Response) -> None:
    if response.status_code >= 400:
        raise BackendError(
            f"backend returned status {response.status_code}",
            response.status_code,
            retry_after=_retry_after(response),
        )


def _retry_after(response: httpx.Response) -> Optional[int]:
    """Seconds from a numeric ``Retry-After`` header, or ``None`` (a date form is ignored)."""
    value = response.headers.get("retry-after", "").strip()
    return int(value) if value.isdigit() else None
