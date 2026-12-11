"""Unit tests for the global error handler (task 4.3, Requirements 6.4, 6.5, 6.6)."""

import httpx
import pytest
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from server.errors import ERROR_TABLE, install_error_handlers, proxy_exception_handler


class _Body(BaseModel):
    model: str
    secret_prompt: int


class _FakeProxyException(Exception):
    def __init__(self, message, code, openai_code=None, provider_specific_fields=None):
        super().__init__(message)
        self.message = message
        self.code = str(code)
        self.openai_code = openai_code
        self.provider_specific_fields = provider_specific_fields
        self.headers = {}


def _app() -> FastAPI:
    app = FastAPI()

    for path in ("/v1/chat/completions", "/other"):

        async def validated(body: _Body):  # noqa: ARG001
            return {}

        app.post(path)(validated)

    @app.get("/v1/models")
    async def models():
        raise HTTPException(404, detail={"code": "model_not_available", "message": "No such model."})

    @app.get("/quota")
    async def quota():
        raise HTTPException(429, detail={"code": "quota_exceeded", "message": "Quota used up."}, headers={"Retry-After": "30", "X-Leak": "x"})

    @app.get("/plain")
    async def plain():
        raise HTTPException(403, detail="Nope.")

    @app.get("/litellm-style")
    async def litellm_style():
        raise HTTPException(401, detail={"error": "Authentication Error: bad key"})

    @app.get("/server-detail")
    async def server_detail():
        raise HTTPException(500, detail="database password=hunter2 failed")

    @app.get("/boom")
    async def boom():
        raise RuntimeError("secret internal text")

    @app.post("/chat/completions")
    async def chat_boom():
        raise RuntimeError("secret internal text")

    @app.get("/proxy")
    async def proxy():
        raise _FakeProxyException("Bad thing.", 400)

    @app.get("/own-worker")
    async def own_worker():
        raise _FakeProxyException(
            "internal worker 7 text", 503, provider_specific_fields={"pleiades_code": "own_worker_unavailable"}
        )

    @app.get("/text-only")
    async def text_only():
        raise _FakeProxyException("own_worker_unavailable: internal worker 7 text", 503)

    install_error_handlers(app)
    app.add_exception_handler(_FakeProxyException, proxy_exception_handler)
    return app


async def _call(method, path, **kwargs):
    transport = httpx.ASGITransport(app=_app(), raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        return await client.request(method, path, **kwargs)


@pytest.mark.asyncio
async def test_missing_model_on_chat_is_400_in_openai_format():
    r = await _call("POST", "/v1/chat/completions", json={"secret_prompt": 1})
    assert r.status_code == 400
    assert r.json() == {
        "error": {"message": "The 'model' field is required.", "type": "invalid_request_error", "code": "missing_model"}
    }


@pytest.mark.asyncio
async def test_validation_error_elsewhere_is_flat_and_drops_input():
    r = await _call("POST", "/other", json={"model": "m", "secret_prompt": "my private prompt"})
    assert r.status_code == 400
    body = r.json()
    assert body["error"] == "invalid_request"
    assert set(body) == {"error", "message", "details"}
    assert "my private prompt" not in r.text


@pytest.mark.asyncio
async def test_specific_code_uses_table_status_and_flat_format():
    r = await _call("GET", "/v1/models")
    assert r.status_code == 404
    assert r.json() == {"error": "model_not_available", "message": "No such model.", "details": {}}


@pytest.mark.asyncio
async def test_retry_after_is_kept_and_other_headers_dropped():
    r = await _call("GET", "/quota")
    assert r.status_code == 429
    assert r.headers["retry-after"] == "30"
    assert "x-leak" not in r.headers
    assert r.json()["error"] == "quota_exceeded"


@pytest.mark.asyncio
async def test_plain_http_exception_gets_generic_code():
    r = await _call("GET", "/plain")
    assert r.status_code == 403
    assert r.json() == {"error": "forbidden", "message": "Nope.", "details": {}}


@pytest.mark.asyncio
async def test_gateway_style_detail_keeps_message_and_status():
    r = await _call("GET", "/litellm-style")
    assert r.status_code == 401
    assert r.json()["error"] == "unauthorized"
    assert r.json()["message"] == "Authentication Error: bad key"


@pytest.mark.asyncio
async def test_server_error_detail_is_not_exposed():
    r = await _call("GET", "/server-detail")
    assert r.status_code == 500
    assert r.json() == {"error": "internal_error", "message": "Internal server error.", "details": {}}
    assert "hunter2" not in r.text


@pytest.mark.asyncio
async def test_unhandled_exception_is_500_without_internal_text():
    r = await _call("GET", "/boom")
    assert r.status_code == 500
    assert r.json()["error"] == "internal_error"
    assert "secret" not in r.text


@pytest.mark.asyncio
async def test_unhandled_exception_on_chat_uses_openai_format():
    r = await _call("POST", "/chat/completions", json={})
    assert r.status_code == 500
    assert r.json() == {
        "error": {"message": "Internal server error.", "type": "server_error", "code": "internal_error"}
    }


@pytest.mark.asyncio
async def test_proxy_style_exception_is_mapped():
    r = await _call("GET", "/proxy")
    assert r.status_code == 400
    assert r.json() == {"error": "invalid_request", "message": "Bad thing.", "details": {}}


@pytest.mark.asyncio
async def test_own_worker_unavailable_from_the_provider_keeps_its_code_and_hides_the_rest():
    r = await _call("GET", "/own-worker")
    assert r.status_code == 503
    assert r.json()["error"] == "own_worker_unavailable"
    assert "worker 7" not in r.text


@pytest.mark.asyncio
async def test_a_code_found_only_in_the_message_text_is_not_trusted():
    r = await _call("GET", "/text-only")
    assert r.status_code == 500
    assert r.json()["error"] == "internal_error"
    assert "worker 7" not in r.text


def test_table_has_the_design_codes_and_statuses():
    expected = {
        "invalid_token": 401,
        "account_pending": 403,
        "identity_unavailable": 503,
        "forbidden_origin": 403,
        "not_found": 404,
        "forbidden": 403,
        "missing_model": 400,
        "model_not_available": 404,
        "quota_exceeded": 429,
        "quota_wait_timeout": 429,
        "max_retries_exceeded": 502,
        "job_timed_out": 504,
        "internal_error": 500,
    }
    for code, status in expected.items():
        assert ERROR_TABLE[code][0] == status
