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


def test_overrides_are_stored_per_lower_case_e_mail_and_feed_the_status(database_url):
    upgrade(database_url)
    ledger = UsageLedger(PostgresUsageStore(database_url), ZoneInfo("America/Sao_Paulo"))
    overrides = PostgresOverrideStore(database_url)
    service = QuotaService(ledger, overrides, {"5h": 1000.0, "week": 2000.0, "month": None}, lambda: NOW)

    async def scenario():
        await ledger.record(
            UsageRecord("user-ana", "m", "m", 40, 60, 1.5, NOW - timedelta(hours=1))
        )
        assert await overrides.get("User-Ana") is None
        await overrides.set("User-Ana", {"5h": 100.0, "week": None, "month": 9000.0}, "admin")
        await overrides.set("user-ana", {"5h": 120.0, "week": None, "month": 9000.0}, "admin")
        stored = await overrides.get("USER-ANA")
        body = await service.response("user-ana")
        removed = await overrides.delete("user-ana")
        return stored, body, removed, await service.limits_for("user-ana")

    stored, body, removed, after = asyncio.run(scenario())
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
