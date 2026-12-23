"""``PostgresReservationStore`` against a real PostgreSQL (a throwaway database)."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace
from zoneinfo import ZoneInfo

import pytest

pytest.importorskip("sqlalchemy")
from sqlalchemy import create_engine, text  # noqa: E402

from server.database import sqlalchemy_url, upgrade  # noqa: E402
from server.quotas.admission import NORMAL, AdmissionState, WindowState  # noqa: E402
from server.quotas.reservations import PostgresReservationStore, admit_with_reservation  # noqa: E402

NOW = datetime(2030, 5, 15, 15, 0, tzinfo=timezone.utc)
USER = "11111111-1111-4111-8111-111111111111"
LIMIT = 100.0


def decide(settled, held_total, held_count):
    windows = {name: WindowState(used=used, limit=LIMIT) for name, used in settled.items()}
    held = {name: held_total for name in windows}
    return admit_with_reservation(
        AdmissionState(windows=windows, idle_hardware=False), held, held_count=held_count, in_flight_cap=50
    )


def usage(weighted=30.0, **extra):
    fields = dict(
        email="label", model="m", requested_model="m", input_tokens=10, output_tokens=20, weight=1.0,
        weighted_tokens=weighted, at=NOW, worker_id=None, local=False, client="other",
    )
    return SimpleNamespace(**{**fields, **extra})


def make(database_url):
    upgrade(database_url)
    return PostgresReservationStore(database_url, ZoneInfo("America/Sao_Paulo"))


def test_concurrent_admissions_of_one_user_never_exceed_the_quota(database_url):
    store = make(database_url)

    async def scenario():
        return await asyncio.gather(*(store.reserve(USER, 40.0, decide, NOW) for _ in range(8)))

    results = asyncio.run(scenario())
    admitted = [r for r in results if r.reservation_id is not None]
    # 0 held -> 40 -> 80 -> 120: the third sees 80 < 100 and is admitted; the fourth sees 120 >= 100.
    assert len(admitted) == 3
    assert all(r.admission.kind == NORMAL for r in admitted)
    engine = create_engine(sqlalchemy_url(database_url))
    with engine.connect() as conn:
        assert conn.execute(text("SELECT count(*) FROM pleiades.quota_reservations WHERE state = 'held'")).scalar_one() == 3
    engine.dispose()
    store.dispose()


def test_settle_writes_usage_and_state_in_one_transaction(database_url):
    store = make(database_url)

    async def scenario():
        rid = (await store.reserve(USER, 40.0, decide, NOW)).reservation_id
        ok = await store.settle(rid, usage(), NOW)
        again = await store.settle(rid, usage(), NOW)
        return rid, ok, again

    rid, ok, again = asyncio.run(scenario())
    assert ok is True and again is False
    engine = create_engine(sqlalchemy_url(database_url))
    with engine.connect() as conn:
        row = conn.execute(text("SELECT state, usage_id FROM pleiades.quota_reservations WHERE id = :i"), {"i": rid}).one()
        assert row.state == "settled" and row.usage_id is not None
        rows = conn.execute(text("SELECT user_id::text AS u, partial, weighted_tokens FROM pleiades.usage")).all()
        assert [(r.u, r.partial, float(r.weighted_tokens)) for r in rows] == [(USER, False, 30.0)]

    # A settlement whose usage row cannot be written leaves the reservation held and writes nothing.
    async def failing():
        rid2 = (await store.reserve(USER, 1.0, decide, NOW)).reservation_id
        with pytest.raises(Exception):
            await store.settle(rid2, usage(client="browser"), NOW)  # violates the client CHECK
        return rid2

    rid2 = asyncio.run(failing())
    with engine.connect() as conn:
        assert conn.execute(text("SELECT state FROM pleiades.quota_reservations WHERE id = :i"), {"i": rid2}).scalar_one() == "held"
        assert conn.execute(text("SELECT count(*) FROM pleiades.usage")).scalar_one() == 1
    engine.dispose()
    store.dispose()


def test_settled_usage_counts_and_partial_flag(database_url):
    store = make(database_url)

    async def scenario():
        rid = (await store.reserve(USER, 10.0, decide, NOW)).reservation_id
        await store.settle(rid, usage(weighted=95.0), NOW, partial=True)
        return await store.reserve(USER, 10.0, decide, NOW)

    result = asyncio.run(scenario())
    assert result.admission.kind == NORMAL  # 95 < 100: still inside
    engine = create_engine(sqlalchemy_url(database_url))
    with engine.connect() as conn:
        assert conn.execute(text("SELECT partial FROM pleiades.usage")).scalar_one() is True
    engine.dispose()
    store.dispose()


def test_release_sweep_startup_release_and_purge(database_url):
    store = make(database_url)

    async def scenario():
        a = (await store.reserve(USER, 1.0, decide, NOW, ttl_seconds=60)).reservation_id
        b = (await store.reserve(USER, 1.0, decide, NOW, ttl_seconds=900)).reservation_id
        c = (await store.reserve(USER, 1.0, decide, NOW, ttl_seconds=900)).reservation_id
        released = await store.release(a, NOW), await store.release(a, NOW)
        later = NOW + timedelta(seconds=61)
        swept = await store.sweep_expired(later)
        startup = await store.release_all_held(later, later)
        purged = await store.purge_old(NOW + timedelta(days=8))
        return b, c, released, swept, startup, purged

    b, c, released, swept, startup, purged = asyncio.run(scenario())
    assert released == (True, False) and swept == 0 and startup == 2 and purged == 3
    store.dispose()


def test_settle_of_an_expired_reservation_writes_the_usage_once(database_url):
    store = make(database_url)

    async def scenario():
        rid = (await store.reserve(USER, 5.0, decide, NOW, ttl_seconds=60)).reservation_id
        await store.sweep_expired(NOW + timedelta(seconds=61))
        late = await store.settle(rid, usage(weighted=7.0), NOW + timedelta(seconds=90))
        again = await store.settle(rid, usage(weighted=7.0), NOW + timedelta(seconds=91))
        return rid, late, again

    rid, late, again = asyncio.run(scenario())
    assert late is True and again is False
    engine = create_engine(sqlalchemy_url(database_url))
    with engine.connect() as conn:
        row = conn.execute(text("SELECT state, usage_id FROM pleiades.quota_reservations WHERE id = :i"), {"i": rid}).one()
        assert row.state == "settled" and row.usage_id is not None
        assert conn.execute(text("SELECT count(*) FROM pleiades.usage")).scalar_one() == 1
    engine.dispose()
    store.dispose()
