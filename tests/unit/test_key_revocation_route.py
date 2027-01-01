"""Unit tests for ``POST /v1/pleiades/key-revocations`` (Requirements 9.2, 9.3, 9.4).

The cache is a recording double with the ``drop_user(user_id) -> int`` signature of ``KeyCache``.
"""

from __future__ import annotations

import asyncio

import httpx
import pytest

from server.auth.custom_auth import parse_addresses
from server.identity.revocation import PATH, KeyRevocationMiddleware

SERVICE_KEY = "service-key-value"
USER_ID = "0b1c2d3e-4f50-4a6b-8c7d-9e0f1a2b3c4d"
ALLOWED = parse_addresses("203.0.113.0/24")


class RecordingCache:
    def __init__(self) -> None:
        self.dropped: list[str] = []

    def drop_user(self, user_id: str) -> int:
        self.dropped.append(user_id)
        return 1


async def _inner(scope, receive, send):  # reached only when the middleware passes the request on
    await send({"type": "http.response.start", "status": 299, "headers": []})
    await send({"type": "http.response.body", "body": b""})


def _call(cache, *, origin="203.0.113.5", method="POST", path=PATH, key=SERVICE_KEY, content=None, json_body=None):
    app = KeyRevocationMiddleware(_inner, cache, SERVICE_KEY, ALLOWED)

    async def run():
        transport = httpx.ASGITransport(app=app, client=(origin, 1234))
        async with httpx.AsyncClient(transport=transport, base_url="http://t") as client:
            headers = {"authorization": f"Bearer {key}"} if key is not None else {}
            kwargs = {"content": content} if content is not None else {"json": json_body}
            return await client.request(method, path, headers=headers, **kwargs)

    return asyncio.run(run())


def test_valid_signal_drops_the_user_and_answers_204():
    cache = RecordingCache()
    response = _call(cache, json_body={"user_id": USER_ID.upper()})
    assert response.status_code == 204
    assert response.content == b""
    assert cache.dropped == [USER_ID]


def test_wrong_key_is_refused_and_changes_nothing():
    cache = RecordingCache()
    response = _call(cache, key="other", json_body={"user_id": USER_ID})
    assert response.status_code == 403
    assert response.json()["error"] == "forbidden_origin"
    assert cache.dropped == []


def test_missing_key_is_refused_and_changes_nothing():
    cache = RecordingCache()
    response = _call(cache, key=None, json_body={"user_id": USER_ID})
    assert response.status_code == 403
    assert cache.dropped == []


def test_origin_outside_allowed_addresses_is_refused_and_changes_nothing():
    cache = RecordingCache()
    response = _call(cache, origin="198.51.100.9", json_body={"user_id": USER_ID})
    assert response.status_code == 403
    assert response.json()["error"] == "forbidden_origin"
    assert cache.dropped == []


def test_refusal_wins_over_a_malformed_body():
    cache = RecordingCache()
    assert _call(cache, origin="198.51.100.9", content=b"not json").status_code == 403


def test_malformed_bodies_are_rejected_with_400_invalid_request():
    bodies = [
        b"",
        b"not json",
        b"[]",
        b"{}",
        b'{"user_id": 5}',
        b'{"user_id": null}',
        b'{"user_id": "not-a-uuid"}',
        b'{"user_id": "{0b1c2d3e-4f50-4a6b-8c7d-9e0f1a2b3c4d}"}',
        b'{"user_id": "' + b"a" * 5000 + b'"}',
    ]
    for body in bodies:
        cache = RecordingCache()
        response = _call(cache, content=body)
        assert response.status_code == 400, body
        assert response.json()["error"] == "invalid_request"
        assert cache.dropped == []


def test_other_paths_and_methods_pass_through():
    cache = RecordingCache()
    assert _call(cache, path="/v1/pleiades/quota", json_body={}).status_code == 299
    assert _call(cache, method="GET", json_body=None).status_code == 299
    assert cache.dropped == []


def test_signal_clears_only_that_users_entries_in_the_real_key_cache():
    from server.auth.key_status import Identity, KeyCache

    other = "11111111-2222-4333-8444-555555555555"
    cache = KeyCache(30)
    cache.put("k1", Identity(email="label-a", user_id=USER_ID))
    cache.put("k2", Identity(email="label-a", user_id=USER_ID))
    cache.put("k3", Identity(email="label-b", user_id=other))
    assert _call(cache, json_body={"user_id": USER_ID}).status_code == 204
    assert cache.get("k1") is None and cache.get("k2") is None
    assert cache.get("k3") is not None


def test_signal_reaches_the_cache_that_the_gateway_entry_point_reads():
    """The revocation route and ``custom_auth`` (the chat routes) must share one Key_Cache (Requirement 9.2)."""
    from types import SimpleNamespace

    pytest.importorskip("litellm")
    from server.auth import custom_auth as module
    from server.auth.key_status import KeyCache, KeyStatusClient
    from server.config import GatewayConfig

    calls: list[int] = []

    def key_status(request: httpx.Request) -> httpx.Response:
        calls.append(1)
        if len(calls) > 1:  # the key was replaced in Rocket Web after the first validation
            return httpx.Response(401, json={"detail": "invalid key"})
        return httpx.Response(200, json={"id": USER_ID, "email": "label-a", "role": "user"})

    cache = KeyCache(30)
    authenticator = module.build_authenticator(
        {},
        config=GatewayConfig(client_port=4000, worker_port=4001, admin_port=4443),
        make_token=lambda identity: identity.user_id,
        key_status=KeyStatusClient("http://rocket.invalid", cache=cache, transport=httpx.MockTransport(key_status)),
    )
    request = SimpleNamespace(scope={"server": ("127.0.0.1", 4000)}, client=None, headers={})
    # The gateway loads the entry point from the file next to its config, a second copy of the module.
    import importlib.util

    spec = importlib.util.spec_from_file_location(module.__name__, module.__file__)
    loaded_copy = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(loaded_copy)
    assert loaded_copy is not module
    previous = module._authenticator
    module.install_authenticator(authenticator)
    try:
        key = "sk-" + "a" * 32
        assert asyncio.run(loaded_copy.custom_auth(request, key)) == USER_ID
        assert asyncio.run(loaded_copy.custom_auth(request, key)) == USER_ID and len(calls) == 1  # from the cache
        assert _call(authenticator.key_cache, json_body={"user_id": USER_ID}).status_code == 204
        try:
            asyncio.run(loaded_copy.custom_auth(request, key))
        except Exception as error:  # noqa: BLE001 - the gateway exception type carries the 401
            assert "invalid_token" in str(getattr(error, "message", error)) or getattr(error, "code", None) in (401, "401")
        else:
            raise AssertionError("a revoked key was accepted by custom_auth")
        assert len(calls) == 2
    finally:
        module._authenticator = previous
