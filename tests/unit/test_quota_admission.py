"""Admission by quota and the Retry-After rule."""
from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from server.provider.broker import JobBroker, JobFailed
from server.quotas.admission import (
    LOW,
    NORMAL,
    REJECT,
    WAIT_LOW,
    AdmissionService,
    AdmissionState,
    WindowState,
    admit,
    low_priority_wait_seconds,
    over_quota_mode,
    seconds_until_free,
)
from server.quotas.ledger import WINDOWS, MemoryUsageStore, UsageLedger, UsageRecord, window_starts
from server.quotas.limits import MemoryOverrideStore, QuotaService, WindowStatus
from server.quotas.reservations import MemoryReservationStore
from server.scheduler.queue import LOW_PRIORITY, NORMAL_PRIORITY

SAO_PAULO = ZoneInfo("America/Sao_Paulo")
NOW = datetime(2030, 5, 15, 15, 0, tzinfo=timezone.utc)


def state(used=0.0, limit=None, frees_in=0.0, idle=False, mode="reject"):
    return AdmissionState({"5h": WindowState(used, limit, frees_in)}, idle, mode, 30.0)


def test_inside_the_limit_is_normal_priority_even_without_idle_hardware():
    result = admit(state(used=99, limit=100))
    assert (result.kind, result.priority) == (NORMAL, NORMAL_PRIORITY)


def test_no_limit_is_never_over_quota():
    assert admit(state(used=10**9, limit=None)).kind == NORMAL


def test_over_quota_with_idle_hardware_is_accepted_with_low_priority():
    result = admit(state(used=100, limit=100, idle=True))
    assert (result.kind, result.priority) == (LOW, LOW_PRIORITY)


def test_over_quota_without_idle_hardware_rejects_in_reject_mode():
    result = admit(state(used=100, limit=100, frees_in=600.2))
    assert (result.kind, result.retry_after) == (REJECT, 601)


def test_over_quota_without_idle_hardware_waits_in_wait_mode():
    result = admit(state(used=100, limit=100, mode="wait"))
    assert (result.kind, result.priority, result.wait_seconds) == (WAIT_LOW, LOW_PRIORITY, 30.0)


def test_retry_after_is_at_least_sixty_seconds_and_follows_the_slowest_exceeded_window():
    windows = {
        "5h": WindowState(10, 10, 5.0),
        "week": WindowState(50, 50, 7200.0),
        "month": WindowState(1, 1000, 99999.0),
    }
    assert admit(AdmissionState(windows, False)).retry_after == 7200
    assert admit(state(used=1, limit=1, frees_in=5.0)).retry_after == 60


def test_five_hour_window_frees_when_enough_old_usage_ages_out():
    status = WindowStatus(300.0, 250.0, NOW - timedelta(hours=5))
    events = [(NOW - timedelta(hours=4), 40.0), (NOW - timedelta(hours=3), 20.0), (NOW - timedelta(hours=1), 240.0)]
    # Dropping the first row leaves 260 (still over 250). Dropping the second leaves 240.
    assert seconds_until_free("5h", status, events, NOW, SAO_PAULO) == pytest.approx(2 * 3600)


def test_five_hour_window_with_zero_limit_never_frees_before_the_whole_window():
    status = WindowStatus(5.0, 0.0, NOW - timedelta(hours=5))
    assert seconds_until_free("5h", status, [(NOW - timedelta(hours=1), 5.0)], NOW, SAO_PAULO) == 5 * 3600


def test_week_and_month_free_at_the_next_calendar_boundary():
    status = WindowStatus(10.0, 5.0, NOW)
    # 2030-05-15 is a Wednesday. The next Monday starts 2030-05-20 00:00 in Sao Paulo (03:00 UTC).
    week = seconds_until_free("week", status, [], NOW, SAO_PAULO)
    assert NOW + timedelta(seconds=week) == datetime(2030, 5, 20, 3, 0, tzinfo=timezone.utc)
    month = seconds_until_free("month", status, [], NOW, SAO_PAULO)
    assert NOW + timedelta(seconds=month) == datetime(2030, 6, 1, 3, 0, tzinfo=timezone.utc)
    december = datetime(2030, 12, 20, 12, 0, tzinfo=timezone.utc)
    seconds = seconds_until_free("month", status, [], december, SAO_PAULO)
    assert december + timedelta(seconds=seconds) == datetime(2031, 1, 1, 3, 0, tzinfo=timezone.utc)


def test_environment_settings():
    assert over_quota_mode({}) == "reject"
    assert over_quota_mode({"PLEIADES_OVER_QUOTA_MODE": " WAIT "}) == "wait"
    with pytest.raises(ValueError):
        over_quota_mode({"PLEIADES_OVER_QUOTA_MODE": "queue"})
    assert low_priority_wait_seconds({}) == 120.0
    assert low_priority_wait_seconds({"PLEIADES_LOW_PRIORITY_WAIT_SECONDS": "7.5"}) == 7.5
    with pytest.raises(ValueError):
        low_priority_wait_seconds({"PLEIADES_LOW_PRIORITY_WAIT_SECONDS": "-1"})


HEAVY = "5a1f3c2e-9b44-4d6a-8e07-1c2d3e4f5a6b"
LIGHT = "c3d4e5f6-0a1b-4c2d-8e3f-4a5b6c7d8e9f"


def make_admission(idle, mode="reject", limit=100.0, in_flight_cap=4, reservations=None):
    store = MemoryUsageStore()
    ledger = UsageLedger(store, SAO_PAULO)
    quota = QuotaService(ledger, MemoryOverrideStore(), {"5h": limit, "week": None, "month": None}, lambda: NOW)

    def settled(user_id, now):
        starts = window_starts(now, SAO_PAULO)
        return {
            name: sum(r.weighted_tokens for r in store.records if r.user_id == user_id and starts[name] <= r.at <= now)
            for name in WINDOWS
        }

    async def probe(model):
        return idle

    reservations = reservations or MemoryReservationStore(settled)
    service = AdmissionService(
        quota, ledger, probe, reservations, mode=mode, in_flight_cap=in_flight_cap, clock=lambda: NOW
    )
    return service, store


def spend(store, user_id, tokens, age):
    record = UsageRecord(user_id, f"{user_id}@example.test", "m", "m", tokens, 0, 1.0, NOW - age)
    asyncio.run(store.insert(record))


def test_service_reads_usage_and_decides_per_person():
    service, store = make_admission(idle=False)
    spend(store, HEAVY, 150, timedelta(hours=2))
    spend(store, LIGHT, 10, timedelta(hours=2))
    heavy = asyncio.run(service.decide(HEAVY, "m"))
    assert heavy.kind == REJECT and heavy.retry_after == 3 * 3600 and heavy.reservation_id is None
    assert asyncio.run(service.decide(LIGHT, "m")).kind == NORMAL


def test_own_gpu_requests_are_never_held_back_by_the_quota_and_hold_no_reservation():
    service, store = make_admission(idle=False)
    spend(store, HEAVY, 500, timedelta(hours=1))
    admission = asyncio.run(service.decide(HEAVY, "minha-gpu/m"))
    assert admission.kind == NORMAL and admission.reservation_id is None
    assert service._reservations.rows() == []


def test_an_admitted_request_holds_its_weighted_estimate():
    service, _ = make_admission(idle=False)
    admission = asyncio.run(service.decide(LIGHT, "m", token_estimate=40))
    (row,) = service._reservations.rows()
    assert admission.reservation_id == row.id and row.state == "held"
    assert (row.user_id, row.estimated) == (LIGHT, 40.0)


def test_held_reservations_count_against_the_window_before_the_new_one_is_added():
    service, _ = make_admission(idle=False, limit=100.0)
    first = asyncio.run(service.decide(LIGHT, "m", token_estimate=100))
    second = asyncio.run(service.decide(LIGHT, "m", token_estimate=100))
    third = asyncio.run(service.decide(LIGHT, "m", token_estimate=100))
    assert (first.kind, second.kind, third.kind) == (NORMAL, REJECT, REJECT)
    assert len(service._reservations.rows()) == 1
    assert third.retry_after == 60  # held reservations only: no known free time, so the minimum


def test_over_quota_with_idle_hardware_still_holds_a_reservation():
    service, store = make_admission(idle=True)
    spend(store, HEAVY, 150, timedelta(hours=2))
    admission = asyncio.run(service.decide(HEAVY, "m", token_estimate=10))
    assert admission.kind == LOW and admission.reservation_id is not None
    assert admission.retry_after == 3 * 3600


def test_user_at_the_in_flight_cap_gets_too_many_requests_and_no_reservation():
    service, _ = make_admission(idle=False, limit=None, in_flight_cap=2)
    kinds = [asyncio.run(service.decide(LIGHT, "m", token_estimate=1)).kind for _ in range(3)]
    assert kinds == [NORMAL, NORMAL, "too_many_requests"]
    assert len(service._reservations.rows()) == 2


def test_auto_weighs_one_and_other_models_use_their_multiplier():
    service, _ = make_admission(idle=False, limit=None)

    async def multiplier(model):
        return 2.5

    service._multiplier_of = multiplier
    asyncio.run(service.decide(LIGHT, "m", token_estimate=10))
    asyncio.run(service.decide(LIGHT, "auto", token_estimate=10))
    assert [r.estimated for r in service._reservations.rows()] == [25.0, 10.0]


def test_a_failing_reservation_store_propagates_so_nothing_is_admitted_without_one():
    class Broken:
        async def reserve(self, *args, **kwargs):
            raise RuntimeError("database down")

    service, _ = make_admission(idle=False, reservations=Broken())
    with pytest.raises(RuntimeError):
        asyncio.run(service.decide(LIGHT, "m"))

class _Queue:
    lease_seconds = 30.0

    def __init__(self):
        self.priorities = []
        self.cancelled = []

    async def enqueue(self, job_id, email, model, payload=None, *, priority=0, stream=False):
        self.priorities.append(priority)

    async def cancel(self, job_id):
        self.cancelled.append(job_id)

    async def status(self, job_id):
        from server.scheduler.queue import JobStatus

        return JobStatus("queued", None, None)


class _Hub:
    def add_job_listener(self, listener):
        pass


def test_a_wait_low_request_that_gets_no_worker_fails_with_the_retry_after():
    queue = _Queue()
    broker = JobBroker(queue, _Hub(), job_timeout=5, poll_interval=0.05)

    async def scenario():
        pieces = broker.submit("u", "m", {}, stream=False, priority=LOW_PRIORITY, wait_seconds=0.2, retry_after=900)
        with pytest.raises(JobFailed) as caught:
            async for _ in pieces:
                pass
        return caught.value

    failure = asyncio.run(scenario())
    assert (failure.code, failure.status_code, failure.retry_after) == ("quota_wait_timeout", 429, 900)
    assert queue.priorities == [LOW_PRIORITY] and len(queue.cancelled) == 1


def test_request_token_estimate_uses_messages_tools_and_max_tokens():
    from server.quotas.reservations import request_token_estimate

    data = {"messages": [{"role": "user", "content": "abc"}], "tools": [], "max_tokens": 10}
    prompt = -(-len(b'[{"role":"user","content":"abc"}]') // 3) + -(-len(b"[]") // 3)
    assert request_token_estimate(data, {}) == prompt + 10
    assert request_token_estimate({**data, "max_tokens": None, "max_completion_tokens": 7}, {}) == prompt + 7
    assert request_token_estimate({**data, "max_tokens": "x"}, {}) == prompt + 2048
    assert request_token_estimate({**data, "max_tokens": 10**9}, {}) == prompt + 8192
