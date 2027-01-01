"""PostgresBackendStore against a real PostgreSQL (spec distributed-inference-workers, task 6.2)."""
from __future__ import annotations

import asyncio

import pytest

pytest.importorskip("sqlalchemy")

from server.backends.registry import (  # noqa: E402
    BackendNotFound,
    BackendRegistry,
    DuplicateBackend,
    PostgresBackendStore,
)
from server.database import upgrade  # noqa: E402

KEY = "k-test-0123456789abcdef"


def _seal(value: str) -> bytes:
    return b"sealed:" + value[::-1].encode()


def _open(sealed: bytes) -> str:
    return sealed[len(b"sealed:"):].decode()[::-1]


def test_crud_against_postgres(database_url):
    upgrade(database_url)
    store = PostgresBackendStore(database_url)

    async def scenario():
        reg = BackendRegistry(store, _seal, _open)
        backend = await reg.create_backend("main", "admin")
        with pytest.raises(DuplicateBackend):
            await reg.create_backend("main", "admin")
        inst = await reg.add_instance(backend.id, "chat", "https://llm.example.test/v1", 3, KEY)
        assert inst.has_api_key and inst.state == "available" and KEY not in repr(inst)
        assert await reg.get_api_key(inst.id) == KEY
        assert [i.id for i in await reg.list_instances(backend.id)] == [inst.id]

        updated = await reg.update_instance(inst.id, base_url="http://llm.example.test:9000", concurrency_limit=5, api_key=None)
        assert updated.insecure_channel and updated.concurrency_limit == 5 and not updated.has_api_key
        assert await reg.get_api_key(inst.id) is None

        down = await reg.record_probe(inst.id, False, "timeout")
        assert down.state == "unavailable" and down.last_error == "timeout" and down.last_probe_at

        with pytest.raises(BackendNotFound):
            await reg.get_instance("not-a-uuid")
        await reg.delete_backend(backend.id)  # cascades to the instance
        assert await reg.list_instances() == []
        with pytest.raises(BackendNotFound):
            await reg.delete_instance(inst.id)

    try:
        asyncio.run(scenario())
    finally:
        store.dispose()
