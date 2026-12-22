"""Personal key authentication follows the Rocket Web answer.


For any answer of the key-status endpoint (status, body, network failure) the outcome is
fixed by the key-status contract: 200 with role user/admin gives the identity with the e-mail
received, 200 with role pending gives ``account_pending``, 401 gives ``invalid_token`` and
everything else (other statuses, invalid bodies, timeouts, network errors) gives
``identity_unavailable``.
"""

from __future__ import annotations

import asyncio
import json
from typing import Optional

import httpx
from hypothesis import given, settings, strategies as st

from server.auth.key_status import (
    ACCOUNT_PENDING,
    IDENTITY_UNAVAILABLE,
    INVALID_TOKEN,
    AuthError,
    KeyStatusClient,
)

_EMAIL = st.builds(
    lambda local, domain: f"{local}@{domain}.example",
    st.text(alphabet="abcdefghijklmnopqrstuvwxyz0123456789._", min_size=1, max_size=12),
    st.text(alphabet="abcdefghijklmnopqrstuvwxyz", min_size=1, max_size=10),
)
_KEY = st.text(alphabet="abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-", min_size=1, max_size=40)

_OK = st.builds(
    lambda role, email, extra: ("ok", 200, {"role": role, "email": email, **extra}, role, email),
    st.sampled_from(["user", "admin"]),
    _EMAIL,
    st.fixed_dictionaries({"id": st.uuids().map(str)}, optional={"name": st.text(max_size=8)}),
)
_PENDING = st.builds(
    lambda email: ("code", 200, {"role": "pending", "email": email}, ACCOUNT_PENDING, None), _EMAIL
)
_UNAUTHORIZED = st.just(("code", 401, {"error": "x"}, INVALID_TOKEN, None))
_OTHER_STATUS = st.builds(
    lambda status: ("code", status, {"role": "user", "email": "a-USER"}, IDENTITY_UNAVAILABLE, None),
    st.sampled_from([201, 204, 301, 400, 403, 404, 429, 500, 502, 503, 504]),
)
_BAD_BODY = st.one_of(
    st.just({"role": "superuser", "email": "a-USER"}),
    st.just({"role": "user"}),
    st.just({"role": "user", "email": "a-USER"}),
    st.just({"role": "user", "email": "a-USER", "id": "u1"}),
    st.just({"role": "user", "email": "   "}),
    st.just({"role": "admin", "email": 5}),
    st.just({}),
    st.just([1, 2]),
).map(lambda body: ("code", 200, body, IDENTITY_UNAVAILABLE, None))
_RAW_BAD = st.just(("raw", 200, b"not json", IDENTITY_UNAVAILABLE, None))
_NETWORK = st.sampled_from([httpx.ConnectTimeout("t"), httpx.ConnectError("c"), httpx.ReadError("r")]).map(
    lambda error: ("error", 0, error, IDENTITY_UNAVAILABLE, None)
)

_SCENARIO = st.one_of(_OK, _PENDING, _UNAUTHORIZED, _OTHER_STATUS, _BAD_BODY, _RAW_BAD, _NETWORK)


async def _validate(scenario: tuple, key: str):
    kind, status, payload, _, _ = scenario
    seen: list[httpx.Request] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(request)
        if kind == "error":
            raise payload
        if kind == "raw":
            return httpx.Response(status, content=payload)
        return httpx.Response(status, content=json.dumps(payload).encode())

    client = KeyStatusClient("https://rocket.example", transport=httpx.MockTransport(handler))
    try:
        try:
            return await client.validate(key), seen
        except AuthError as error:
            return error, seen
    finally:
        await client.aclose()


@settings(max_examples=100, deadline=None)
@given(scenario=_SCENARIO, key=_KEY)
def test_authentication_follows_rocket_web_answer(scenario, key):
    kind, _, payload, expected, email = scenario
    outcome, seen = asyncio.run(_validate(scenario, key))

    assert len(seen) == 1
    assert seen[0].headers["authorization"] == f"Bearer {key}"
    if kind == "ok":
        assert not isinstance(outcome, AuthError)
        assert outcome.email == email
        assert outcome.role == expected
    else:
        assert isinstance(outcome, AuthError)
        assert outcome.code == expected
        assert outcome.status_code == {INVALID_TOKEN: 401, ACCOUNT_PENDING: 403, IDENTITY_UNAVAILABLE: 503}[expected]


@settings(max_examples=100, deadline=None)
@given(key=st.just(""))
def test_empty_key_is_invalid_without_calling_rocket(key: Optional[str]):
    outcome, seen = asyncio.run(_validate(("code", 200, {}, INVALID_TOKEN, None), key))
    assert isinstance(outcome, AuthError) and outcome.code == INVALID_TOKEN
    assert seen == []
