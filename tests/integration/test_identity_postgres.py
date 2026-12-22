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
