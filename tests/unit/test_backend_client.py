"""Unit tests of server/backends/client.py. Validates: Requirements 14.3, 14.9, 14.10, 15.2."""

import asyncio
import ssl

import httpx
import pytest

from server.backends.client import BackendClient, BackendError


def run(coro):
    return asyncio.run(coro)


def make(handler, key="secret-key", base="http://backend.test/v1"):
    return BackendClient(base, key, transport=httpx.MockTransport(handler))


def test_get_models_sends_api_key_and_returns_data():
    seen = {}

    def handler(request):
        seen["key"] = request.headers.get("x-api-key")
        seen["path"] = request.url.path
        return httpx.Response(200, json={"data": [{"id": "m1", "max_model_len": 4096}]})

    assert run(make(handler).get_models()) == [{"id": "m1", "max_model_len": 4096}]
    assert seen == {"key": "secret-key", "path": "/v1/models"}


def test_no_key_means_no_header():
    seen = {}

    def handler(request):
        seen["has"] = "x-api-key" in request.headers
        return httpx.Response(200, json={"data": []})

    run(make(handler, key=None).get_models())
    assert seen["has"] is False


def test_chat_forces_non_streaming_and_error_status_raises():
    def ok(request):
        assert b'"stream":false' in request.content.replace(b" ", b"")
        return httpx.Response(200, json={"choices": []})

    assert run(make(ok).chat({"model": "m1", "stream": True})) == {"choices": []}
    with pytest.raises(BackendError) as info:
        run(make(lambda r: httpx.Response(404)).chat({"model": "m1"}))
    assert info.value.status_code == 404


def test_stream_chat_yields_chunks_until_done():
    sse = 'data: {"a": 1}\n\n: keepalive\n\ndata: {"a": 2}\n\ndata: [DONE]\n\ndata: {"a": 3}\n\n'

    async def collect():
        client = make(lambda r: httpx.Response(200, text=sse))
        return [c async for c in client.stream_chat({"model": "m1"})]

    assert run(collect()) == [{"a": 1}, {"a": 2}]


def test_stream_chat_error_status_raises():
    async def collect():
        client = make(lambda r: httpx.Response(500))
        return [c async for c in client.stream_chat({"model": "m1"})]

    with pytest.raises(BackendError) as info:
        run(collect())
    assert info.value.status_code == 500


def test_unreachable_backend_raises_backend_error():
    def handler(request):
        raise httpx.ConnectError("down")

    with pytest.raises(BackendError):
        run(make(handler).get_models())


def test_https_verifies_certificates_with_trust_bundle(tmp_path):
    client = BackendClient("https://backend.test/v1", env={"PLEIADES_TRUST_BUNDLE": str(tmp_path / "none.pem")})
    ctx = client._client._transport._pool._ssl_context
    assert ctx.verify_mode == ssl.CERT_REQUIRED
    assert ctx.check_hostname is True
