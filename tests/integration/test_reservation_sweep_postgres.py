"""Startup release and periodic sweep of reservations against a real PostgreSQL (a throwaway database).

**Validates: Requirements 7.1, 8.4**
"""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

pytest.importorskip("sqlalchemy")
from sqlalchemy import create_engine, text  # noqa: E402

from server.database import sqlalchemy_url, upgrade  # noqa: E402
from server.quotas.admission import NORMAL, Admission  # noqa: E402
from server.quotas.reservation_sweep import ReservationSweeper  # noqa: E402
from server.quotas.reservations import PostgresReservationStore  # noqa: E402

NOW = datetime(2030, 5, 15, 15, 0, tzinfo=timezone.utc)
USER = "11111111-1111-4111-8111-111111111111"


def admit_all(settled, held_total, held_count):
    return Admission(NORMAL, 0)


def states(database_url):
    engine = create_engine(sqlalchemy_url(database_url))
    with engine.connect() as conn:
        rows = conn.execute(text("SELECT id, state FROM pleiades.quota_reservations ORDER BY id")).all()
    engine.dispose()
    return {row.id: row.state for row in rows}


def test_startup_release_then_sweep_expire_and_purge(database_url):
    upgrade(database_url)
    store = PostgresReservationStore(database_url, ZoneInfo("America/Sao_Paulo"))
    start = NOW + timedelta(minutes=1)
    sweeper = ReservationSweeper(store, started_at=start, clock=lambda: start)

    async def reserve(ttl, at):
        return (await store.reserve(USER, 1.0, admit_all, at, ttl_seconds=ttl)).reservation_id

    async def scenario():
        previous = await reserve(900, NOW)  # created before this process started
        released = await sweeper.release_startup()
        current = await reserve(60, start + timedelta(seconds=1))  # created by this process
        keeps = await reserve(900, start + timedelta(seconds=1))
        before_due = await sweeper.sweep(start + timedelta(seconds=30))
        after_due = await sweeper.sweep(start + timedelta(seconds=120))
        return previous, current, keeps, released, tuple(before_due), tuple(after_due)

    previous, current, keeps, released, before_due, after_due = asyncio.run(scenario())
    assert released == 1 and before_due == (0, 0) and after_due == (1, 0)
    assert states(database_url) == {previous: "released", current: "expired", keeps: "held"}

    # 8 days later the sweep expires the last held row and purges every row that ended more than 7 days ago.
    result = asyncio.run(sweeper.sweep(start + timedelta(days=8)))
    assert tuple(result) == (1, 3) and states(database_url) == {}
    store.dispose()
