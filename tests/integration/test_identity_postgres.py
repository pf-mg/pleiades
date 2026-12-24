"""Identity store against a real PostgreSQL (a throwaway database)."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest

pytest.importorskip("sqlalchemy")

from server.database import upgrade  # noqa: E402
from server.identity.records import PostgresIdentityStore  # noqa: E402

NOW = datetime(2030, 5, 15, 15, 0, tzinfo=timezone.utc)
ANA = "11111111-1111-4111-8111-111111111111"
BIA = "22222222-2222-4222-8222-222222222222"


def test_upsert_is_throttled_and_forced_by_an_email_change(database_url):
    upgrade(database_url)
    store = PostgresIdentityStore(database_url)
    assert store.upsert(ANA, "ana-label", NOW, name="Ana") is True
    assert store.upsert(ANA, "ana-label", NOW + timedelta(seconds=59)) is False
    assert store.upsert(ANA, "ana-label-2", NOW + timedelta(seconds=60)) is True
    assert store.upsert(ANA, "ana-label-2", NOW + timedelta(seconds=121)) is True
    record = store.get(ANA)
    assert record is not None
    assert record.email == "ana-label-2"
    assert record.first_seen_at == NOW
    assert record.last_seen_at == NOW + timedelta(seconds=121)
    assert store.get(BIA) is None


def test_list_page_and_search(database_url):
    upgrade(database_url)
    store = PostgresIdentityStore(database_url)
    store.upsert(ANA, "ana-label", NOW, name="Ana")
    store.upsert(BIA, "bia_100%-label", NOW + timedelta(minutes=1))
    rows, total = store.list_page(1, 1)
    assert total == 2 and [r.user_id for r in rows] == [BIA]
    rows, _ = store.list_page(2, 1)
    assert [r.user_id for r in rows] == [ANA]
    assert [r.user_id for r in store.search("ANA")] == [ANA]
    assert [r.user_id for r in store.search("_100%")] == [BIA]
    assert [r.user_id for r in store.search("2222")] == [BIA]


def test_service_key_write_keeps_the_key_snapshot_and_the_name(database_url):
    upgrade(database_url)
    store = PostgresIdentityStore(database_url)
    created = NOW - timedelta(days=3)
    assert store.upsert(ANA, "ana-label", NOW, name="Ana", key_created_at=created, key_last_used_at=NOW)
    assert store.upsert(ANA, "ana-new-label", NOW + timedelta(seconds=1), key_snapshot=False)
    record = store.get(ANA)
    assert record.email == "ana-new-label"
    assert record.name == "Ana"
    assert record.key_created_at == created and record.key_last_used_at == NOW
