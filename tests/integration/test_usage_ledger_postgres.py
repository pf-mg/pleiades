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


def usage(email, at, **extra):
    fields = dict(model="m", requested_model="m", input_tokens=40, output_tokens=60, weight=1.5, at=at)
    return UsageRecord(email=email, **{**fields, **extra})


def test_windows_are_summed_from_the_usage_table(database_url):
    upgrade(database_url)
    ledger = UsageLedger(PostgresUsageStore(database_url), ZoneInfo("America/Sao_Paulo"))

    async def scenario():
        await ledger.record(usage("User-Ana", NOW - timedelta(hours=1)))
        await ledger.record(usage("user-ana", NOW - timedelta(hours=7)))
        await ledger.record(usage("user-ana", NOW - timedelta(days=40)))
        await ledger.record(usage("user-bob", NOW - timedelta(hours=1)))
        await ledger.record(usage("user-ana", NOW - timedelta(hours=1), weight=0.0, local=True))
        return await ledger.window_totals("user-ana", NOW)

    assert asyncio.run(scenario()) == {"5h": 150.0, "week": 300.0, "month": 300.0}


def test_the_database_refuses_a_negative_weight_and_an_unknown_client(database_url):
    upgrade(database_url)
    store = PostgresUsageStore(database_url)
    for bad in ({"weight": -1.0}, {"client": "browser"}):
        with pytest.raises(Exception):
            asyncio.run(store.insert(usage("user-ana", NOW, **bad)))


def test_worker_owner_is_read_from_the_workers_table(database_url):
    upgrade(database_url)
    engine = create_engine(sqlalchemy_url(database_url))
    with engine.begin() as conn:
        conn.execute(
            text(
                'INSERT INTO "pleiades"."workers" (id, name, token_hash, state, owner_email, sharing, os) '
                "VALUES ('w1', 'one', 'h1', 'offline', 'user-ana', 'private', 'linux'), "
                "('w2', 'two', 'h2', 'offline', NULL, 'shared', 'linux')"
            )
        )
    owners = PostgresWorkerOwners(database_url)
    assert asyncio.run(owners("w1")) == "user-ana"
    assert asyncio.run(owners("w2")) is None
    assert asyncio.run(owners("missing")) is None
    engine.dispose()
