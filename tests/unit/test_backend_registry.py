"""Backend and instance registry (spec distributed-inference-workers, task 6.2; requirements 14.1, 14.2, 14.9)."""
from __future__ import annotations

import asyncio
import logging

import pytest

from server.backends.registry import (
    BackendNotFound,
    BackendRegistry,
    DuplicateBackend,
    InvalidBackend,
    MemoryBackendStore,
    SecretUnavailable,
    open_api_key,
    seal_api_key,
)

KEY = "k-test-0123456789abcdef"
URL = "https://llm.example.test/v1"


def run(coro):
    return asyncio.run(coro)


def _fake_seal(value: str) -> bytes:
    return b"sealed:" + value[::-1].encode()


def _fake_open(sealed: bytes) -> str:
    return sealed[len(b"sealed:"):].decode()[::-1]


def _registry():
    return BackendRegistry(MemoryBackendStore(), _fake_seal, _fake_open)


def test_backend_and_instance_crud_hides_the_key():
    async def scenario():
        reg = _registry()
        backend = await reg.create_backend("  main  ", "admin")
        assert backend.name == "main"
        inst = await reg.add_instance(backend.id, "chat", URL + "/", 4, KEY)
        assert inst.base_url == URL and inst.has_api_key and not inst.insecure_channel
        assert KEY not in repr(inst) and KEY not in repr(await reg.list_instances(backend.id))
        assert await reg.get_api_key(inst.id) == KEY

        kept = await reg.update_instance(inst.id, concurrency_limit=8)
        assert kept.concurrency_limit == 8 and await reg.get_api_key(inst.id) == KEY
        rotated = await reg.update_instance(inst.id, api_key="other-key")
        assert await reg.get_api_key(inst.id) == "other-key" and rotated.has_api_key
        cleared = await reg.update_instance(inst.id, api_key=None)
        assert not cleared.has_api_key and await reg.get_api_key(inst.id) is None

        plain = await reg.add_instance(backend.id, "speech", "http://llm.example.test:9000", 1)
        assert plain.insecure_channel and not plain.has_api_key

        await reg.delete_instance(inst.id)
        with pytest.raises(BackendNotFound):
            await reg.get_instance(inst.id)
        await reg.delete_backend(backend.id)
        assert await reg.list_instances() == []

    run(scenario())


def test_probe_state_is_recorded_and_error_truncated():
    async def scenario():
        reg = _registry()
        b = await reg.create_backend("main", "admin")
        i = await reg.add_instance(b.id, "ocr", URL, 2)
        down = await reg.record_probe(i.id, False, "x" * 2000)
        assert down.state == "unavailable" and len(down.last_error) == 500 and down.last_probe_at
        up = await reg.record_probe(i.id, True)
        assert up.state == "available" and up.last_error is None

    run(scenario())


@pytest.mark.parametrize(
    "kind,url,limit",
    [
        ("embedding", URL, 1),
        ("chat", "ftp://llm.example.test", 1),
        ("chat", "https://", 1),
        ("chat", "https://user:pw@[::1]:8443", 1),
        ("chat", "https://llm.example.test/v1?token=1", 1),
        ("chat", URL, 0),
        ("chat", URL, True),
    ],
)
def test_invalid_instance_is_refused(kind, url, limit):
    async def scenario():
        reg = _registry()
        b = await reg.create_backend("main", "admin")
        with pytest.raises(InvalidBackend):
            await reg.add_instance(b.id, kind, url, limit)

    run(scenario())


def test_name_rules_duplicates_and_unknown_ids():
    async def scenario():
        reg = _registry()
        for bad in ("", "   ", "a" * 101, None):
            with pytest.raises(InvalidBackend):
                await reg.create_backend(bad, "admin")
        await reg.create_backend("main", "admin")
        with pytest.raises(DuplicateBackend):
            await reg.create_backend("main", "admin")
        with pytest.raises(BackendNotFound):
            await reg.add_instance("no-such-id", "chat", URL, 1)
        with pytest.raises(BackendNotFound):
            await reg.delete_backend("no-such-id")

    run(scenario())


def test_failed_encryption_does_not_leak_the_key(monkeypatch):
    def boom(value):
        raise SecretUnavailable("the API key could not be encrypted")

    async def scenario():
        reg = BackendRegistry(MemoryBackendStore(), boom, _fake_open)
        b = await reg.create_backend("main", "admin")
        with pytest.raises(SecretUnavailable) as err:
            await reg.add_instance(b.id, "chat", URL, 1, KEY)
        assert KEY not in str(err.value)
        assert await reg.list_instances() == []

    run(scenario())


def test_gateway_helper_round_trip_without_logging_the_key(monkeypatch, caplog):
    try:  # the helper needs the gateway's full dependency set, present in the gateway image only
        from litellm.proxy.common_utils import encrypt_decrypt_utils  # noqa: F401
    except ImportError:
        pytest.skip("gateway dependencies are not installed here")
    pytest.importorskip("nacl")
    pytest.importorskip("backoff")
    monkeypatch.setenv("LITELLM_SALT_KEY", "sk-test-salt-key-for-unit-tests-0123456789")
    caplog.set_level(logging.DEBUG)
    sealed = seal_api_key(KEY)
    assert isinstance(sealed, bytes) and KEY.encode() not in sealed
    assert open_api_key(sealed) == KEY
    monkeypatch.setenv("LITELLM_SALT_KEY", "sk-another-salt-key-for-unit-tests-9876543210")
    with pytest.raises(SecretUnavailable) as err:
        open_api_key(sealed)
    assert KEY not in str(err.value)
    assert KEY not in caplog.text
