"""Property 1: Weekly schedule.

*For any* check state and instant, ``next_run_delay`` is 0 when there is no installer or no recorded check;
otherwise ``max(0, last_check_at + 7 days - now)`` seconds, never above 7 days.

**Validates: Requirements 1.1**
"""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

from hypothesis import given, settings, strategies as st

from server.workers.runtime_installers import next_run_delay

WEEK = 7 * 24 * 3600.0
_TIMES = st.datetimes(
    min_value=datetime(2020, 1, 1), max_value=datetime(2040, 1, 1), timezones=st.just(timezone.utc)
)


@settings(max_examples=200)
@given(last=_TIMES, now=_TIMES, as_text=st.booleans())
def test_delay_is_remaining_time_of_the_week(last, now, as_text):
    state = {"last_check_at": last.isoformat() if as_text else last}
    expected = min(max(0.0, (last + timedelta(days=7) - now).total_seconds()), WEEK)
    delay = next_run_delay(state, now, True)
    assert delay == expected
    assert 0.0 <= delay <= WEEK


@settings(max_examples=100)
@given(last=_TIMES, now=_TIMES)
def test_delay_is_zero_without_installer(last, now):
    assert next_run_delay({"last_check_at": last}, now, False) == 0.0


@settings(max_examples=100)
@given(now=_TIMES, state=st.sampled_from([None, {}, {"last_check_at": None}, {"last_check_at": ""}]))
def test_delay_is_zero_without_a_recorded_check(now, state):
    assert next_run_delay(state, now, True) == 0.0


@settings(max_examples=100)
@given(last=_TIMES, offset=st.integers(min_value=0, max_value=7 * 24 * 3600))
def test_a_check_made_at_now_minus_offset_waits_the_rest_of_the_week(last, offset):
    now = last + timedelta(seconds=offset)
    assert next_run_delay({"last_check_at": last}, now, True) == WEEK - offset
