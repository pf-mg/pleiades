"""``MemoryReservationStore``: reserve, settle, release, sweep, startup release and purge."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

from server.quotas.admission import NORMAL, Admission, AdmissionState, WindowState
from server.quotas.reservations import (
    EXPIRED,
    HELD,
    PARTIAL_SETTLED,
    RELEASED,
    SETTLED,
    MemoryReservationStore,
    admit_with_reservation,
    advisory_lock_key,
)

NOW = datetime(2030, 5, 15, 15, 0, tzinfo=timezone.utc)
USER = "11111111-1111-4111-8111-111111111111"


def decide_with(limit: float, cap: int = 4):
    def decide(settled, held_total, held_count):
        windows = {name: WindowState(used=used, limit=limit) for name, used in settled.items()}
        held = {name: held_total for name in windows}
        return admit_with_reservation(
            AdmissionState(windows=windows, idle_hardware=False), held, held_count=held_count, in_flight_cap=cap
        )

    return decide


def run(coro):
    return asyncio.run(coro)


def test_reserve_counts_held_total_and_in_flight_cap():
    store = MemoryReservationStore()

    async def scenario():
        first = await store.reserve(USER, 60.0, decide_with(100.0), NOW)
        second = await store.reserve(USER, 60.0, decide_with(100.0), NOW)  # 60 held + 0 used < 100: admitted
        third = await store.reserve(USER, 60.0, decide_with(100.0), NOW)  # 120 held >= 100: rejected
        return first, second, third

    first, second, third = run(scenario())
    assert first.admission.kind == NORMAL and first.reservation_id is not None
    assert second.admission.kind == NORMAL
    assert third.admission.kind != NORMAL and third.reservation_id is None
    assert len(store.rows()) == 2


def test_in_flight_cap_refuses_without_reserving():
    store = MemoryReservationStore()

    async def scenario():
        for _ in range(2):
            await store.reserve(USER, 1.0, decide_with(1e9, cap=2), NOW)
        return await store.reserve(USER, 1.0, decide_with(1e9, cap=2), NOW)

    result = run(scenario())
    assert result.admission.kind == "too_many_requests" and result.reservation_id is None


def test_settle_and_release_apply_once():
    store = MemoryReservationStore()
    usage = SimpleNamespace(weighted_tokens=5.0)

    async def scenario():
        a = (await store.reserve(USER, 1.0, decide_with(100.0), NOW)).reservation_id
        b = (await store.reserve(USER, 1.0, decide_with(100.0), NOW)).reservation_id
        c = (await store.reserve(USER, 1.0, decide_with(100.0), NOW)).reservation_id
        return (
            await store.settle(a, usage, NOW),
            await store.settle(a, usage, NOW),
            await store.release(a, NOW),
            await store.settle(b, usage, NOW, partial=True),
            await store.release(c, NOW),
            await store.settle(c, usage, NOW),
        )

    assert run(scenario()) == (True, False, False, True, True, False)
    assert [r.state for r in store.rows()] == [SETTLED, PARTIAL_SETTLED, RELEASED]
    assert len(store.usage_rows) == 2


def test_sweep_startup_release_and_purge():
    store = MemoryReservationStore()

    async def scenario():
        await store.reserve(USER, 1.0, decide_with(100.0), NOW, ttl_seconds=60)
        await store.reserve(USER, 1.0, decide_with(100.0), NOW, ttl_seconds=900)
        later = NOW + timedelta(seconds=61)
        swept = await store.sweep_expired(later)
        released = await store.release_all_held(later, later)
        purged_early = await store.purge_old(later)
        purged = await store.purge_old(NOW + timedelta(days=8, seconds=901))
        return swept, released, purged_early, purged

    assert run(scenario()) == (1, 1, 0, 2)
    assert store.rows() == []


def test_expired_reservation_is_not_held_and_states_are_recorded():
    store = MemoryReservationStore()

    async def scenario():
        await store.reserve(USER, 1.0, decide_with(100.0), NOW, ttl_seconds=60)
        await store.sweep_expired(NOW + timedelta(seconds=60))

    run(scenario())
    assert [r.state for r in store.rows()] == [EXPIRED] and HELD != EXPIRED


def test_advisory_lock_key_is_stable_and_per_user():
    assert advisory_lock_key(USER) == advisory_lock_key(USER.upper())
    assert advisory_lock_key(USER) != advisory_lock_key("22222222-2222-4222-8222-222222222222")
    assert -(2**63) <= advisory_lock_key(USER) < 2**63
    assert isinstance(Admission(NORMAL, 0), Admission)


def test_settle_of_an_expired_reservation_writes_the_usage_once():
    # A request longer than the TTL: the sweep expired the reservation, the usage is still real.
    store = MemoryReservationStore()
    usage = SimpleNamespace(weighted_tokens=5.0)

    async def scenario():
        rid = (await store.reserve(USER, 1.0, decide_with(100.0), NOW, ttl_seconds=60)).reservation_id
        await store.sweep_expired(NOW + timedelta(seconds=61))
        late = await store.settle(rid, usage, NOW + timedelta(seconds=90))
        again = await store.settle(rid, usage, NOW + timedelta(seconds=91))
        released = await store.release(rid, NOW)
        return late, again, released

    assert run(scenario()) == (True, False, False)
    assert [r.state for r in store.rows()] == [SETTLED] and len(store.usage_rows) == 1


def test_settle_of_a_released_reservation_writes_nothing():
    store = MemoryReservationStore()

    async def scenario():
        rid = (await store.reserve(USER, 1.0, decide_with(100.0), NOW)).reservation_id
        await store.release(rid, NOW)
        return await store.settle(rid, SimpleNamespace(weighted_tokens=5.0), NOW)

    assert run(scenario()) is False and store.usage_rows == []
