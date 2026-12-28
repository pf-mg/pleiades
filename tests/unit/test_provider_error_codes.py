"""Provider errors reach the client with their code and status through the structured field."""

from __future__ import annotations

import httpx
import pytest
from fastapi import FastAPI

from server.errors import (
    ERROR_TABLE,
    PLEIADES_CODE_FIELD,
    PROVIDER_MESSAGES,
    install_error_handlers,
    proxy_exception_handler,
)
from server.provider.broker import JobFailed, failure_for
from server.scheduler import retry

CASES = [
    ("worker_lost", 502, None),
    ("max_retries_exceeded", 502, None),
    ("job_timed_out", 504, None),
    ("quota_wait_timeout", 429, 90),
    ("own_worker_unavailable", 503, None),
    ("own_worker_paused", 503, None),
]


class _GatewayLikeException(Exception):
    """What the gateway raises: its own message text, the status as ``code`` and the provider fields."""

    def __init__(self, status: int, code: str, retry_after) -> None:
        super().__init__("litellm.SomeError: PleiadesException - internal text")
        self.message = "litellm.SomeError: PleiadesException - internal text"
        self.code = str(status)
        self.openai_code = None
        self.provider_specific_fields = {PLEIADES_CODE_FIELD: code}
        self.headers = {"Retry-After": str(retry_after)} if retry_after else {}


def _app(status: int, code: str, retry_after) -> FastAPI:
    app = FastAPI()

    async def fail():
        raise _GatewayLikeException(status, code, retry_after)

    app.post("/v1/chat/completions")(fail)
    app.get("/flat")(fail)
    install_error_handlers(app)
    app.add_exception_handler(_GatewayLikeException, proxy_exception_handler)
    return app


@pytest.mark.asyncio
@pytest.mark.parametrize(("code", "status", "retry_after"), CASES)
async def test_provider_error_reaches_the_client_with_its_code_status_and_fixed_text(code, status, retry_after):
    assert ERROR_TABLE[code][0] == status
    # The gateway may report another status (a 500 from its own mapping); the code fixes the one the client sees.
    transport = httpx.ASGITransport(app=_app(500, code, retry_after), raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        chat = await client.post("/v1/chat/completions", json={})
        flat = await client.get("/flat")
    assert chat.status_code == flat.status_code == status
    assert chat.json()["error"] == {"message": PROVIDER_MESSAGES[code], "type": ERROR_TABLE[code][1], "code": code}
    assert flat.json() == {"error": code, "message": PROVIDER_MESSAGES[code], "details": {}}
    assert "internal text" not in chat.text + flat.text
    assert (chat.headers.get("retry-after") == str(retry_after)) if retry_after else ("retry-after" not in chat.headers)


def test_failure_for_uses_the_table_codes_and_statuses():
    for code, state, expected in (
        ("worker_lost", retry.STATE_EXCEEDED, "max_retries_exceeded"),
        ("timeout", retry.STATE_FAILED, "job_timed_out"),
        ("worker_lost", retry.STATE_FAILED, "worker_lost"),
    ):
        failure = failure_for(code, state)
        assert (failure.code, failure.status_code) == (expected, ERROR_TABLE[expected][0])


@pytest.mark.parametrize(("code", "status", "retry_after"), CASES)
def test_the_provider_error_carries_the_code_as_data(code, status, retry_after):
    pytest.importorskip("litellm", reason="gateway package not installed in this environment")
    from server.provider.provider import _public_error  # noqa: PLC0415

    error = _public_error(JobFailed(code, "Fixed text.", status, retry_after))
    assert error.status_code == status
    assert error.body["provider_specific_fields"] == {PLEIADES_CODE_FIELD: code}
    assert code not in error.message
    assert getattr(error, "headers", {}).get("Retry-After") == (str(retry_after) if retry_after else None)
