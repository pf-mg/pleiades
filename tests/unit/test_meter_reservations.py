"""``UsageMeter`` with a reservation: settle, partial close, release, and the write-failure path."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

from server.quotas.ledger import MemoryUsageStore, UsageLedger
from server.quotas.meter import UsageMeter
from server.quotas.reservation_sweep import ReservationSweeper
from server.quotas.reservations import EXPIRED, HELD, PARTIAL_SETTLED, RELEASED, SETTLED, MemoryReservationStore
from server.quotas.admission import NORMAL, Admission

NOW = datetime(2030, 5, 15, 15, 0, tzinfo=timezone.utc)
USER = "11111111-1111-4111-8111-111111111111"


def admit_all(settled, held_total, held_count):
    return Admission(NORMAL, 0)


def build(store=None):
    usage = MemoryUsageStore()
    reservations = store or MemoryReservationStore()

    async def multiplier_of(model):
        return 2.0

    async def owner_of(worker_id):
        return None

    meter = UsageMeter(UsageLedger(usage), multiplier_of, owner_of, lambda: NOW, reservations=reservations)
    return meter, reservations, usage


async def reserve(reservations):
    return (await reservations.reserve(USER, 10.0, admit_all, NOW)).reservation_id


def test_close_settles_the_reservation_with_the_real_tokens():
    meter, reservations, usage = build()

    async def scenario():
        rid = await reserve(reservations)
        ticket = await meter.open("m", "m", rid)
        return rid, await meter.close(ticket, "label", None, 10, 5, user_id=USER)

    rid, weighted = asyncio.run(scenario())
    assert weighted == 30.0
    assert reservations.rows()[0].state == SETTLED and rid == reservations.rows()[0].id
    assert [r.weighted_tokens for r in reservations.usage_rows] == [30.0]
    assert usage.records == []  # written by the store in the settlement, not twice


def test_partial_close_charges_the_estimate_and_flags_the_row():
    meter, reservations, _ = build()

    async def scenario():
        rid = await reserve(reservations)
        ticket = await meter.open("m", "m", rid, prompt_estimate=10)
        return await meter.partial_close(ticket, "label", None, 7, user_id=USER)

    assert asyncio.run(scenario()) == (10 + 3) * 2.0
    assert reservations.rows()[0].state == PARTIAL_SETTLED
    row = reservations.usage_rows[0]
    assert row.partial is True and row.weighted_tokens == 26.0


def test_release_gives_the_reservation_back_without_usage():
    meter, reservations, _ = build()

    async def scenario():
        ticket = await meter.open("m", "m", await reserve(reservations))
        return await meter.release(ticket), await meter.release(ticket)

    assert asyncio.run(scenario()) == (True, False)
    assert reservations.rows()[0].state == RELEASED and reservations.usage_rows == []


def test_failed_settlement_is_logged_and_leaves_the_reservation_held(caplog):
    class Broken(MemoryReservationStore):
        async def settle(self, *args, **kwargs):
            raise RuntimeError("database down")

    meter, reservations, _ = build(Broken())

    async def scenario():
        ticket = await meter.open("m", "m", await reserve(reservations))
        return await meter.close(ticket, "label", None, 10, 5, user_id=USER)

    assert asyncio.run(scenario()) == 30.0  # the answer still gets its weighted tokens
    assert reservations.rows()[0].state == HELD
    assert "could not be recorded" in caplog.text


def test_sweeper_releases_old_held_marks_expired_and_purges():
    reservations = MemoryReservationStore()
    sweeper = ReservationSweeper(reservations, started_at=NOW + timedelta(minutes=1), clock=lambda: NOW + timedelta(minutes=1))

    async def scenario():
        old = await reservations.reserve(USER, 1.0, admit_all, NOW, ttl_seconds=900)
        released = await sweeper.release_startup()
        fresh = await reservations.reserve(USER, 1.0, admit_all, NOW + timedelta(minutes=2), ttl_seconds=60)
        swept = await sweeper.sweep(NOW + timedelta(minutes=4))
        purged = await sweeper.sweep(NOW + timedelta(days=8))
        return old, fresh, released, swept, purged

    old, fresh, released, swept, purged = asyncio.run(scenario())
    assert released == 1 and tuple(swept) == (1, 0) and tuple(purged) == (0, 2)
