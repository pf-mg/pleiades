"""Unit tests for ``IdentityRecorder``: the Identity_Record written on authentication (Requirement 1.7)."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

from server.auth.key_status import Identity
from server.identity.records import IdentityRecorder, MemoryIdentityStore

ANA = "11111111-1111-4111-8111-111111111111"
START = datetime(2030, 5, 15, 15, 0, tzinfo=timezone.utc)


class Clock:
    def __init__(self) -> None:
        self.now = START

    def __call__(self) -> datetime:
        return self.now


class CountingStore(MemoryIdentityStore):
    def __init__(self) -> None:
        super().__init__()
        self.calls = 0

    def upsert(self, *args, **kwargs) -> bool:
        self.calls += 1
        return super().upsert(*args, **kwargs)


class FailingStore(MemoryIdentityStore):
    def upsert(self, *args, **kwargs) -> bool:
        raise RuntimeError("database down")


def test_first_request_writes_and_the_same_email_inside_the_interval_does_not():
    store, clock = CountingStore(), Clock()
    record = IdentityRecorder(store, clock)
    asyncio.run(record(Identity(email="ana-label", user_id=ANA, name="Ana"), True))
    clock.now += timedelta(seconds=30)
    asyncio.run(record(Identity(email="ana-label", user_id=ANA), True))
    assert store.calls == 1
    assert store.get(ANA).email == "ana-label" and store.get(ANA).name == "Ana"


def test_an_email_change_writes_at_once_and_keeps_the_key_snapshot_on_the_service_path():
    store, clock = CountingStore(), Clock()
    record = IdentityRecorder(store, clock)
    created = START - timedelta(days=2)
    asyncio.run(record(Identity(email="ana-label", user_id=ANA, name="Ana", key_created_at=created), True))
    clock.now += timedelta(seconds=1)
    asyncio.run(record(Identity(email="ana-new-label", user_id=ANA), False))
    saved = store.get(ANA)
    assert store.calls == 2
    assert saved.email == "ana-new-label" and saved.name == "Ana" and saved.key_created_at == created


def test_after_the_interval_the_record_is_written_again():
    store, clock = CountingStore(), Clock()
    record = IdentityRecorder(store, clock)
    asyncio.run(record(Identity(email="ana-label", user_id=ANA), True))
    clock.now += timedelta(seconds=60)
    asyncio.run(record(Identity(email="ana-label", user_id=ANA), True))
    assert store.calls == 2 and store.get(ANA).last_seen_at == clock.now


def test_a_failed_write_does_not_raise_and_is_retried_on_the_next_request():
    record = IdentityRecorder(FailingStore(), Clock())
    asyncio.run(record(Identity(email="ana-label", user_id=ANA), True))
    asyncio.run(record(Identity(email="ana-label", user_id=ANA), True))
    assert ANA not in record._seen
