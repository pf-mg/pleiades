"""Weights, usage ledger windows and the meter."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

from hypothesis import given, settings
from hypothesis import strategies as st

from server.audit import AuditEvent
from server.governance.catalog import CatalogService, MemoryCatalogStore, ModelProfile
from server.quotas.ledger import MemoryUsageStore, UsageLedger, UsageRecord, window_starts
from server.quotas.meter import UsageMeter
from server.quotas.weights import weight, weighted_tokens

SAO_PAULO = ZoneInfo("America/Sao_Paulo")
UTC = timezone.utc


def run(coro):
    return asyncio.run(coro)


def test_auto_weighs_one_whatever_the_model_multiplier():
    assert weight("user-ana", "auto", None, 4.0) == 1


def test_specific_model_weighs_its_multiplier():
    assert weight("user-ana", "big-model", None, 4.0) == 4.0


def test_job_on_the_owner_worker_weighs_zero_for_auto_and_specific_models():
    assert weight("User-Ana", "auto", "user-ana", 4.0) == 0
    assert weight("user-ana", "big-model", "USER-ANA", 4.0) == 0
    assert weight("user-ana", "minha-gpu/big-model", None, 4.0) == 0


def test_other_users_on_a_worker_with_an_owner_pay_the_normal_weight():
    assert weight("user-bob", "big-model", "user-ana", 4.0) == 4.0


@given(st.integers(0, 10**6), st.integers(0, 10**6), st.sampled_from([0.0, 0.5, 1.0, 3.0]))
def test_weighted_tokens_scale_the_sum_of_input_and_output(input_tokens, output_tokens, factor):
    assert weighted_tokens(input_tokens, output_tokens, factor) == (input_tokens + output_tokens) * factor


def record(user_id, at, tokens=100, weight_=1.0, **extra):
    extra.setdefault("email", f"{user_id}@example")
    return UsageRecord(
        user_id=user_id, model="m", requested_model="m", input_tokens=tokens, output_tokens=0, weight=weight_, at=at, **extra
    )


def test_calendar_windows_follow_the_configured_zone():
    now = datetime(2030, 5, 15, 2, 30, tzinfo=UTC)
    starts = window_starts(now, SAO_PAULO)
    assert starts["5h"] == now - timedelta(hours=5)
    assert starts["month"] == datetime(2030, 5, 1, tzinfo=SAO_PAULO)
    assert starts["week"] == datetime(2030, 5, 13, tzinfo=SAO_PAULO)
    assert starts["week"].weekday() == 0


def test_window_totals_count_by_user_id_and_window():
    now = datetime(2030, 5, 15, 15, 0, tzinfo=UTC)
    store = MemoryUsageStore()
    ledger = UsageLedger(store, SAO_PAULO)

    async def scenario():
        await ledger.record(record("user-ana", now - timedelta(hours=1), email="Ana.Old@example"))
        await ledger.record(record("user-ana", now - timedelta(hours=6), weight_=2.0))
        await ledger.record(record("user-ana", now - timedelta(days=5)))
        await ledger.record(record("user-ana", now - timedelta(days=30)))
        await ledger.record(record("user-bob", now - timedelta(hours=1)))
        return await ledger.window_totals("user-ana", now)

    assert run(scenario()) == {"5h": 100, "week": 300, "month": 400}


def test_usage_on_the_own_worker_adds_nothing_to_the_windows():
    now = datetime(2030, 5, 15, 15, 0, tzinfo=UTC)
    ledger = UsageLedger(MemoryUsageStore(), SAO_PAULO)

    async def scenario():
        await ledger.record(record("user-ana", now, weight_=0.0, local=True))
        return await ledger.window_totals("user-ana", now)

    assert run(scenario()) == {"5h": 0, "week": 0, "month": 0}


def make_meter(multipliers, owners, now):
    store = MemoryUsageStore()

    async def multiplier_of(model):
        return multipliers.get(model, 1.0)

    async def owner_of(worker_id):
        return owners.get(worker_id)

    return UsageMeter(UsageLedger(store, SAO_PAULO), multiplier_of, owner_of, lambda: now), store


def test_meter_records_weight_and_returns_weighted_tokens():
    now = datetime(2030, 5, 15, 15, 0, tzinfo=UTC)
    meter, store = make_meter({"big": 3.0}, {"w-own": "user-ana"}, now)

    async def scenario():
        specific = await meter.close(await meter.open("big", "big"), "user-ana", "w-shared", 10, 5, user_id="user-ana")
        auto = await meter.close(await meter.open("auto", "big"), "user-ana", "w-shared", 10, 5, user_id="user-ana")
        local = await meter.close(await meter.open("auto", "big"), "user-ana", "w-own", 10, 5, user_id="user-ana")
        return specific, auto, local

    assert run(scenario()) == (45.0, 15.0, 0.0)
    assert [(r.weight, r.local, r.input_tokens, r.output_tokens) for r in store.records] == [
        (3.0, False, 10, 5),
        (1.0, False, 10, 5),
        (0.0, True, 10, 5),
    ]


def test_meter_does_not_record_a_request_without_user_id_and_never_falls_back_to_the_e_mail():
    now = datetime(2030, 5, 15, 15, 0, tzinfo=UTC)
    meter, store = make_meter({}, {}, now)

    async def scenario():
        return await meter.close(await meter.open("m", "m"), "user-ana@example", None, 3, 4)

    assert run(scenario()) == 7.0
    assert store.records == []


def test_multiplier_change_applies_only_to_requests_opened_after_it():
    now = datetime(2030, 5, 15, 15, 0, tzinfo=UTC)
    multipliers = {"big": 2.0}
    meter, store = make_meter(multipliers, {}, now)

    async def scenario():
        running = await meter.open("big", "big")
        multipliers["big"] = 5.0
        before = await meter.close(running, "user-ana", None, 10, 0, user_id="user-ana")
        after = await meter.close(await meter.open("big", "big"), "user-ana", None, 10, 0, user_id="user-ana")
        return before, after

    assert run(scenario()) == (20.0, 50.0)


def test_meter_keeps_the_answer_when_the_store_fails():
    now = datetime(2030, 5, 15, 15, 0, tzinfo=UTC)

    class Broken(MemoryUsageStore):
        async def insert(self, record):
            raise RuntimeError("database down")

    async def multiplier_of(model):
        return 2.0

    async def owner_of(worker_id):
        return None

    meter = UsageMeter(UsageLedger(Broken(), SAO_PAULO), multiplier_of, owner_of, lambda: now)

    async def scenario():
        return await meter.close(await meter.open("m", "m"), "user-ana", None, 3, 4, user_id="user-ana")

    assert run(scenario()) == 14.0


def test_multiplier_change_is_audited_with_old_and_new_value():
    events: list[AuditEvent] = []

    async def sink(event):
        events.append(event)

    service = CatalogService(MemoryCatalogStore(), sink)

    async def scenario():
        await service.save_profile(ModelProfile(model="m", updated_by="x", multiplier=1.0), actor="admin")
        await service.save_profile(ModelProfile(model="m", updated_by="x", multiplier=2.5), actor="admin")
        await service.save_profile(ModelProfile(model="m", updated_by="x", multiplier=2.5, tier=2), actor="admin")
        return await service.multiplier_of("m"), await service.multiplier_of("unknown")

    assert run(scenario()) == (2.5, 1.0)
    changes = [e for e in events if e.action == "model_profile.multiplier_changed"]
    assert len(changes) == 1
    assert (changes[0].actor, changes[0].target, dict(changes[0].details)) == ("admin", "m", {"from": 1.0, "to": 2.5})


@settings(max_examples=100)
@given(
    st.lists(st.tuples(st.integers(0, 6 * 24 * 3600), st.integers(0, 5000)), max_size=30),
)
def test_five_hour_window_equals_the_sum_of_records_inside_it(entries):
    now = datetime(2030, 5, 15, 15, 0, tzinfo=UTC)
    ledger = UsageLedger(MemoryUsageStore(), SAO_PAULO)

    async def scenario():
        for age, tokens in entries:
            await ledger.record(record("user-ana", now - timedelta(seconds=age), tokens=tokens))
        return await ledger.window_totals("user-ana", now)

    totals = run(scenario())
    expected = sum(t for age, t in entries if age <= 5 * 3600)
    assert totals["5h"] == expected
    assert totals["5h"] <= totals["week"] <= totals["month"]


def test_weighted_tokens_of_a_stream_are_kept_by_call_id_until_forgotten():
    from server.quotas import meter

    meter.remember_weighted("call-1", 12.5)
    meter.remember_weighted(None, 99.0)
    assert meter.peek_weighted("call-1") == 12.5
    assert meter.peek_weighted("call-2") is None
    meter.forget_weighted("call-1")
    assert meter.peek_weighted("call-1") is None


def test_pending_weighted_tokens_are_bounded():
    from server.quotas import meter

    for index in range(meter.MAX_PENDING + 5):
        meter.remember_weighted(f"bulk-{index}", 1.0)
    assert meter.peek_weighted("bulk-0") is None
    assert meter.peek_weighted(f"bulk-{meter.MAX_PENDING + 4}") == 1.0
    for index in range(meter.MAX_PENDING + 5):
        meter.forget_weighted(f"bulk-{index}")
