import asyncio

import httpx
import pytest

from server.auth.key_status import (
    AuthError,
    Identity,
    KeyCache,
    KeyStatusClient,
    cache_seconds_from_env,
    hash_key,
)

UID = "0b0c9a52-3f0e-4a57-9d3e-5f5a1c1d2e3f"
KEY = "sk-" + "a" * 32
EMAIL = "person" + chr(64) + "example.test"


def _client(handler, cache=None):
    return KeyStatusClient("http://rocket.invalid/", cache=cache, transport=httpx.MockTransport(handler))


def _validate(handler, cache=None, key=KEY):
    async def run():
        client = _client(handler, cache)
        try:
            return await client.validate(key)
        finally:
            await client.aclose()

    return asyncio.run(run())


def _json(status, body):
    return lambda request: httpx.Response(status, json=body)


@pytest.mark.parametrize("role", ["user", "admin"])
def test_success_returns_identity(role):
    seen = {}

    def handler(request):
        seen["auth"] = request.headers["authorization"]
        seen["url"] = str(request.url)
        return httpx.Response(200, json={"id": UID, "name": "N", "email": EMAIL, "role": role})

    identity = _validate(handler)
    assert identity == Identity(email=EMAIL, role=role, user_id=UID, name="N")
    assert seen["auth"] == f"Bearer {KEY}"
    assert seen["url"] == "http://rocket.invalid/api/v1/rocket/key-status"


@pytest.mark.parametrize(
    "handler,code,status",
    [
        (_json(200, {"email": EMAIL, "role": "pending"}), "account_pending", 403),
        (_json(401, {"detail": "invalid key"}), "invalid_token", 401),
        (_json(500, {}), "identity_unavailable", 503),
        (_json(404, {}), "identity_unavailable", 503),
        (_json(200, {"role": "user"}), "identity_unavailable", 503),
        (_json(200, {"email": EMAIL, "role": "other"}), "identity_unavailable", 503),
        (_json(200, ["x"]), "identity_unavailable", 503),
        (lambda r: httpx.Response(200, content=b"not json"), "identity_unavailable", 503),
        (lambda r: (_ for _ in ()).throw(httpx.ConnectError("down")), "identity_unavailable", 503),
        (lambda r: (_ for _ in ()).throw(httpx.ReadTimeout("slow")), "identity_unavailable", 503),
    ],
)
def test_error_mapping(handler, code, status):
    with pytest.raises(AuthError) as info:
        _validate(handler)
    assert info.value.code == code
    assert info.value.status_code == status


def test_empty_key_is_invalid_without_request():
    def handler(request):
        raise AssertionError("no request expected")

    with pytest.raises(AuthError) as info:
        _validate(handler, key="")
    assert info.value.code == "invalid_token"


def test_cache_stores_only_hash_and_expires():
    now = [100.0]
    cache = KeyCache(60, clock=lambda: now[0])
    calls = []

    def handler(request):
        calls.append(1)
        return httpx.Response(200, json={"id": UID, "email": EMAIL, "role": "user"})

    async def run():
        client = _client(handler, cache)
        try:
            await client.validate(KEY)
            await client.validate(KEY)
            assert len(calls) == 1
            now[0] += 60
            await client.validate(KEY)
            assert len(calls) == 2
        finally:
            await client.aclose()

    asyncio.run(run())
    assert list(cache._entries) == [hash_key(KEY)]
    assert KEY not in repr(cache._entries)


def test_failures_are_not_cached():
    cache = KeyCache(60)
    for handler in (_json(401, {}), _json(500, {}), _json(200, {"email": EMAIL, "role": "pending"})):
        with pytest.raises(AuthError):
            _validate(handler, cache)
    assert len(cache) == 0


def test_cache_evicts_oldest_at_capacity():
    cache = KeyCache(60, max_entries=2)
    for key in ("k1", "k2", "k3"):
        cache.put(key, Identity(email=EMAIL))
    assert len(cache) == 2
    assert cache.get("k1") is None
    assert cache.get("k3") is not None


def test_cache_seconds_from_env():
    assert cache_seconds_from_env({}) == 60.0
    assert cache_seconds_from_env({"PLEIADES_KEY_CACHE_SECONDS": "5"}) == 5.0
    assert cache_seconds_from_env({"PLEIADES_KEY_CACHE_SECONDS": "x"}) == 60.0
    assert cache_seconds_from_env({"PLEIADES_KEY_CACHE_SECONDS": "-1"}) == 60.0


def test_key_object_is_parsed_and_missing_id_is_unavailable():
    body = {"id": UID.upper(), "email": EMAIL, "role": "user", "key": {"created_at": 1700000000, "expires_at": None, "last_used_at": 1700000100.5}}
    identity = _validate(_json(200, body))
    assert identity.user_id == UID
    assert identity.key_created_at.timestamp() == 1700000000
    assert identity.key_expires_at is None
    assert identity.key_last_used_at.timestamp() == 1700000100.5
    for bad in ({"email": EMAIL, "role": "user"}, {"id": "u1", "email": EMAIL, "role": "user"}):
        with pytest.raises(AuthError) as info:
            _validate(_json(200, bad))
        assert info.value.code == "identity_unavailable"
