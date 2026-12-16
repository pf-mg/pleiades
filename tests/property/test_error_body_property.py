"""Every error has the format of its route.

For any exception (HTTPException with text, dict or list detail, validation errors, gateway
exceptions and unexpected exceptions) and any route, the body has no stack trace and follows
the route format. Chat routes: ``error`` is an object with text ``message``, ``type`` and
``code``. Other routes: ``error`` and ``message`` are text at the first level.

"""
from __future__ import annotations

import asyncio

import httpx
from fastapi import FastAPI, HTTPException
from hypothesis import HealthCheck, given, settings, strategies as st
from pydantic import BaseModel

from server.errors import ERROR_TABLE, install_error_handlers, proxy_exception_handler

ROUTES = ["/v1/chat/completions", "/chat/completions", "/v1/models", "/pleiades/api/x", "/other"]
CHAT = {"/v1/chat/completions", "/chat/completions"}
TRACE_MARKERS = ("Traceback", 'File "', "stack_trace", "traceback")


class _Body(BaseModel):
    model: str
    n: int


class _FakeProxyException(Exception):
    def __init__(self, message, code, openai_code=None, fields=None):
        super().__init__(message)
        self.message = message
        self.code = code
        self.openai_code = openai_code
        self.provider_specific_fields = fields
        self.headers = {}


_text = st.text(max_size=40)
_known_code = st.sampled_from(sorted(ERROR_TABLE))
_detail = st.one_of(
    _text,
    st.none(),
    st.lists(st.one_of(_text, st.integers()), max_size=3),
    st.fixed_dictionaries({}, optional={"code": st.one_of(_known_code, _text), "error": st.one_of(_known_code, _text),
                                        "message": st.one_of(_text, st.integers(), st.none()), "extra": _text}),
)
_status = st.sampled_from([400, 401, 403, 404, 405, 409, 413, 418, 422, 429, 500, 502, 503, 504])
_kind = st.one_of(
    st.tuples(st.just("http"), _status, _detail),
    st.tuples(st.just("validation"), st.just(0), st.sampled_from(["missing_model", "bad_type", "no_body"])),
    st.tuples(st.just("proxy"), st.one_of(_status.map(str), st.integers(100, 599), _text), _text),
    st.tuples(st.just("unexpected"), st.just(0), _text),
)


def _build_app(kind: str, status, detail, path: str) -> FastAPI:
    app = FastAPI()

    async def handler(body: _Body):  # noqa: ARG001
        return {}

    async def raiser():
        if kind == "http":
            raise HTTPException(status, detail=detail)
        if kind == "proxy":
            raise _FakeProxyException(detail, status)
        raise RuntimeError(f"Traceback (most recent call last): {detail}")

    if kind == "validation":
        app.post(path)(handler)
    else:
        app.post(path)(raiser)
    install_error_handlers(app)
    app.add_exception_handler(_FakeProxyException, proxy_exception_handler)
    return app


async def _call(app: FastAPI, path: str, kind: str, detail) -> httpx.Response:
    transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        if kind == "validation":
            body = {"missing_model": {"n": 1}, "bad_type": {"model": "m", "n": "x"}, "no_body": None}[detail]
            return await client.post(path, json=body) if body is not None else await client.post(path)
        return await client.post(path, json={})


@settings(max_examples=100, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(kind=_kind, path=st.sampled_from(ROUTES))
def test_every_error_has_the_format_of_its_route(kind, path):
    name, status, detail = kind
    response = asyncio.run(_call(_build_app(name, status, detail, path), path, name, detail))
    body = response.json()
    assert response.status_code >= 400
    assert not any(marker in response.text for marker in TRACE_MARKERS)
    if path in CHAT:
        error = body["error"]
        assert isinstance(error, dict)
        for field in ("message", "type", "code"):
            assert isinstance(error[field], str), field
    else:
        assert isinstance(body["error"], str) and body["error"]
        assert isinstance(body["message"], str)
