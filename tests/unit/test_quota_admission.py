"""Admission by quota and the Retry-After rule (Requirements 13.3, 13.4 and 13.5)."""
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
from server.quotas.ledger import MemoryUsageStore, UsageLedger, UsageRecord
from server.quotas.limits import MemoryOverrideStore, QuotaService, WindowStatus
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


def make_admission(idle, mode="reject", limit=100.0):
    store = MemoryUsageStore()
    ledger = UsageLedger(store, SAO_PAULO)
    quota = QuotaService(ledger, MemoryOverrideStore(), {"5h": limit, "week": None, "month": None}, lambda: NOW)

    async def probe(model):
        return idle

    return AdmissionService(quota, ledger, probe, mode=mode, clock=lambda: NOW), store


def spend(store, email, tokens, age):
    record = UsageRecord(email, "m", "m", tokens, 0, 1.0, NOW - age)
    asyncio.run(store.insert(record))


def test_service_reads_usage_and_decides_per_person():
    service, store = make_admission(idle=False)
    spend(store, "heavy-user", 150, timedelta(hours=2))
    spend(store, "light-user", 10, timedelta(hours=2))
    heavy = asyncio.run(service.decide("Heavy-user", "m"))
    assert heavy.kind == REJECT and heavy.retry_after == 3 * 3600
    assert asyncio.run(service.decide("light-user", "m")).kind == NORMAL


def test_own_gpu_requests_are_never_held_back_by_the_quota():
    service, store = make_admission(idle=False)
    spend(store, "heavy-user", 500, timedelta(hours=1))
    assert asyncio.run(service.decide("heavy-user", "minha-gpu/m")).kind == NORMAL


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
