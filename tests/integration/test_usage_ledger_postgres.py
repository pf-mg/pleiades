"""The usage ledger against a real PostgreSQL (a throwaway database)."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

sqlalchemy = pytest.importorskip("sqlalchemy")
from sqlalchemy import create_engine, text  # noqa: E402

from server.database import sqlalchemy_url, upgrade  # noqa: E402
from server.quotas.ledger import PostgresUsageStore, UsageLedger, UsageRecord  # noqa: E402
from server.quotas.meter import PostgresWorkerOwners  # noqa: E402

NOW = datetime(2030, 5, 15, 15, 0, tzinfo=timezone.utc)
ANA = "0b0c9a52-3f0e-4a57-9d3e-5f5a1c1d2e3f"
BOB = "7d1f0c3e-8a64-4b0f-9a55-2c3b4d5e6f70"


def usage(user_id, at, **extra):
    fields = dict(model="m", requested_model="m", input_tokens=40, output_tokens=60, weight=1.5, at=at)
    return UsageRecord(user_id=user_id, email=extra.pop("email", f"{user_id[:4]}@example"), **{**fields, **extra})


def test_windows_are_summed_from_the_usage_table(database_url):
    upgrade(database_url)
    ledger = UsageLedger(PostgresUsageStore(database_url), ZoneInfo("America/Sao_Paulo"))

    async def scenario():
        await ledger.record(usage(ANA, NOW - timedelta(hours=1), email="Ana.Old@example"))
        await ledger.record(usage(ANA, NOW - timedelta(hours=7)))
        await ledger.record(usage(ANA, NOW - timedelta(days=40)))
        await ledger.record(usage(BOB, NOW - timedelta(hours=1)))
        await ledger.record(usage(ANA, NOW - timedelta(hours=1), weight=0.0, local=True))
        return await ledger.window_totals(ANA, NOW)

    assert asyncio.run(scenario()) == {"5h": 150.0, "week": 300.0, "month": 300.0}


def test_the_database_refuses_a_negative_weight_and_an_unknown_client(database_url):
    upgrade(database_url)
    store = PostgresUsageStore(database_url)
    for bad in ({"weight": -1.0}, {"client": "browser"}):
        with pytest.raises(Exception):
            asyncio.run(store.insert(usage(ANA, NOW, **bad)))


def test_worker_owner_is_read_from_the_workers_table(database_url):
    upgrade(database_url)
    engine = create_engine(sqlalchemy_url(database_url))
    with engine.begin() as conn:
        conn.execute(
            text(
                'INSERT INTO "pleiades"."workers" (id, name, token_hash, state, owner_user_id, owner_email, sharing, os) '
                "VALUES ('w1', 'one', 'h1', 'offline', CAST(:ana AS uuid), 'ana-label', 'private', 'linux'), "
                "('w2', 'two', 'h2', 'offline', NULL, NULL, 'shared', 'linux'), "
                "('w3', 'three', 'h3', 'offline', NULL, 'label-only', 'shared', 'linux')"
            ),
            {"ana": ANA},
        )
    owners = PostgresWorkerOwners(database_url)
    # The owner is the User_Id (canonical lower case); the e-mail label is never returned.
    assert asyncio.run(owners("w1")) == ANA.lower()
    assert asyncio.run(owners("w2")) is None
    assert asyncio.run(owners("w3")) is None
    assert asyncio.run(owners("missing")) is None
    engine.dispose()
