"""Retries follow 10, 30 and 90 seconds.

*For any* sequence of failures of one job, a retryable failure number ``n`` (0-based) re-queues the job with
``not_before = now + (10, 30, 90)[n]`` and ``attempt = n + 1``; the failure after the third retry ends the job as
``max_retries_exceeded``; a non-retryable error ends it as ``failed`` at once without counting an attempt.
The SQL shared by the Postgres paths encodes the same schedule.

"""

from __future__ import annotations

import re
from datetime import datetime, timedelta, timezone

from hypothesis import given, settings, strategies as st

from server.scheduler import retry

DELAYS = (10, 30, 90)
_NOW = st.datetimes(min_value=datetime(2020, 1, 1), max_value=datetime(2040, 1, 1), timezones=st.just(timezone.utc))
_RETRYABLE = st.sampled_from(sorted(retry.RETRYABLE_ERRORS))
_NON_RETRYABLE = st.sampled_from(sorted(retry.NON_RETRYABLE_ERRORS))
_UNLISTED = st.text(min_size=1, max_size=20).filter(
    lambda c: c not in retry.RETRYABLE_ERRORS and c not in retry.NON_RETRYABLE_ERRORS
)


def test_the_constants_are_10_30_and_90_seconds_and_three_retries():
    assert retry.RETRY_DELAYS == DELAYS
    assert retry.MAX_RETRIES == 3


@settings(max_examples=100, deadline=None)
@given(st.lists(st.tuples(_NOW, _RETRYABLE), min_size=1, max_size=10))
def test_a_job_failing_repeatedly_follows_the_schedule(failures):
    attempt = 0
    ended = False
    for now, code in failures:
        if ended:
            break
        decision = retry.decide(attempt, code, now)
        if attempt < 3:
            assert decision.state == retry.STATE_QUEUED
            assert decision.attempt == attempt + 1
            assert decision.delay_seconds == DELAYS[attempt]
            assert decision.not_before == now + timedelta(seconds=DELAYS[attempt])
        else:
            assert decision.state == retry.STATE_EXCEEDED
            assert decision.attempt == 4
            assert decision.not_before is None
            ended = True
        attempt = decision.attempt
    # a job that failed four times has run once and been retried three times, never more
    assert attempt <= 4


@settings(max_examples=100, deadline=None)
@given(st.integers(min_value=0, max_value=20), _NOW, _NON_RETRYABLE)
def test_a_non_retryable_error_fails_at_once(attempt, now, code):
    decision = retry.decide(attempt, code, now, worker_says_retryable=True)
    assert (decision.state, decision.attempt, decision.not_before) == (retry.STATE_FAILED, attempt, None)


@settings(max_examples=100, deadline=None)
@given(st.integers(min_value=0, max_value=5), _NOW, _UNLISTED, st.booleans())
def test_an_unlisted_code_follows_what_the_worker_reported(attempt, now, code, says_retryable):
    decision = retry.decide(attempt, code, now, worker_says_retryable=says_retryable)
    if not says_retryable:
        assert decision.state == retry.STATE_FAILED
    elif attempt >= 3:
        assert decision.state == retry.STATE_EXCEEDED
    else:
        assert decision.state == retry.STATE_QUEUED and decision.delay_seconds == DELAYS[attempt]


@settings(max_examples=100, deadline=None)
@given(st.sampled_from(["j.id = :id", "worker_id = ANY(:ids)", "true"]))
def test_the_shared_sql_encodes_the_same_schedule(where):
    sql = retry.requeue_sql(where)
    assert re.findall(r"WHEN (\d+) THEN (\d+)", sql) == [(str(i), str(d)) for i, d in enumerate(DELAYS)]
    assert f"attempt >= {retry.MAX_RETRIES}" in sql
    assert f"'{retry.STATE_EXCEEDED}'" in sql and f"'{retry.STATE_QUEUED}'" in sql
    assert sql.endswith(f"WHERE {where} RETURNING id, state")
