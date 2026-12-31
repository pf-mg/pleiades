"""The retry rule of the job queue."""
from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

from server.scheduler import retry

NOW = datetime(2030, 1, 1, tzinfo=timezone.utc)


def test_retryable_failures_wait_10_30_and_90_seconds_then_exceed():
    attempt, delays = 0, []
    while True:
        decision = retry.decide(attempt, "runtime_unavailable", NOW)
        if decision.state != retry.STATE_QUEUED:
            break
        assert decision.not_before == NOW + timedelta(seconds=decision.delay_seconds)
        delays.append(decision.delay_seconds)
        attempt = decision.attempt
    assert delays == [10, 30, 90]
    assert decision.state == "max_retries_exceeded" and decision.attempt == 4


@pytest.mark.parametrize("code", sorted(retry.NON_RETRYABLE_ERRORS))
def test_non_retryable_errors_fail_at_once_even_when_the_worker_says_retry(code):
    decision = retry.decide(0, code, NOW, worker_says_retryable=True)
    assert (decision.state, decision.attempt, decision.not_before) == ("failed", 0, None)


def test_unknown_codes_follow_the_worker_flag():
    assert retry.is_retryable("something_new", True) is True
    assert retry.is_retryable("something_new", False) is False
    assert retry.is_retryable("timeout", False) is True


def test_every_non_retryable_error_is_documented():
    doc = (Path(__file__).resolve().parents[2] / "docs" / "architecture.md").read_text(encoding="utf-8")
    for code in retry.NON_RETRYABLE_ERRORS | retry.RETRYABLE_ERRORS:
        assert f"`{code}`" in doc


def test_model_offloaded_is_retryable_and_excludes_the_reporting_worker():
    assert retry.is_retryable("model_offloaded") is True
    assert retry.decide(0, "model_offloaded", NOW).state == retry.STATE_QUEUED
    sql = retry.requeue_sql("id = :id")
    assert "excluded_workers = CASE" in sql and "'model_offloaded'" in sql


def test_claim_eligible_skips_an_excluded_worker():
    from server.scheduler.queue import claim_eligible  # noqa: PLC0415

    base = dict(
        job_model="m", job_user_id="u", owner_user_id=None, sharing="shared", fit_status="fits", catalog_state="active"
    )
    assert claim_eligible(**base, worker_id="w1", excluded_workers=["w2"]) is True
    assert claim_eligible(**base, worker_id="w1", excluded_workers=["w1"]) is False
