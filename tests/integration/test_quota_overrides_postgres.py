"""Quota overrides against a real PostgreSQL (a throwaway database)."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

pytest.importorskip("sqlalchemy")

from server.database import upgrade  # noqa: E402
from server.quotas.ledger import PostgresUsageStore, UsageLedger, UsageRecord  # noqa: E402
from server.quotas.limits import PostgresOverrideStore, QuotaService  # noqa: E402

NOW = datetime(2030, 5, 15, 15, 0, tzinfo=timezone.utc)
ANA = "0b0c9a52-3f0e-4a57-9d3e-5f5a1c1d2e3f"


def _count_rows(url):
    from sqlalchemy import create_engine, text  # noqa: PLC0415

    from server.database import sqlalchemy_url  # noqa: PLC0415

    engine = create_engine(sqlalchemy_url(url))
    with engine.connect() as conn:
        count = conn.execute(text('SELECT count(*) FROM "pleiades"."quota_overrides" WHERE user_id = CAST(:u AS uuid)'), {"u": ANA}).scalar()
    engine.dispose()
    return count


def test_overrides_are_stored_per_user_id_and_feed_the_status(database_url):
    upgrade(database_url)
    ledger = UsageLedger(PostgresUsageStore(database_url), ZoneInfo("America/Sao_Paulo"))
    overrides = PostgresOverrideStore(database_url)
    service = QuotaService(ledger, overrides, {"5h": 1000.0, "week": 2000.0, "month": None}, lambda: NOW)

    async def scenario():
        await ledger.record(
            UsageRecord(ANA, "ana@example", "m", "m", 40, 60, 1.5, NOW - timedelta(hours=1))
        )
        assert await overrides.get(ANA.upper()) is None
        await overrides.set(ANA.upper(), {"5h": 100.0, "week": None, "month": 9000.0}, "admin")
        await overrides.set(ANA, {"5h": 120.0, "week": None, "month": 9000.0}, "admin")
        stored = await overrides.get(ANA.upper())
        rows = await asyncio.to_thread(_count_rows, database_url)
        body = await service.response(ANA)
        removed = await overrides.delete(ANA)
        return stored, rows, body, removed, await service.limits_for(ANA)

    stored, rows, body, removed, after = asyncio.run(scenario())
    assert rows == 1
    assert stored == {"5h": 120.0, "week": None, "month": 9000.0}
    assert body["windows"]["5h"]["used"] == 150.0 and body["windows"]["5h"]["exceeded"] is True
    assert body["windows"]["week"]["limit"] == 2000.0
    assert body["windows"]["month"]["limit"] == 9000.0
    assert removed is True
    assert after == {"5h": 1000.0, "week": 2000.0, "month": None}


def test_the_database_refuses_a_negative_limit(database_url):
    upgrade(database_url)
    from sqlalchemy import create_engine, text  # noqa: PLC0415

    from server.database import sqlalchemy_url  # noqa: PLC0415

    engine = create_engine(sqlalchemy_url(database_url))
    with pytest.raises(Exception):
        with engine.begin() as conn:
            conn.execute(text('INSERT INTO "pleiades"."quota_overrides" (email, limit_5h) VALUES (\'user-a\', -1)'))
    with pytest.raises(Exception):
        with engine.begin() as conn:
            conn.execute(text('INSERT INTO "pleiades"."quota_overrides" (email, limit_5h) VALUES (\'USER-A\', 1)'))
    engine.dispose()
