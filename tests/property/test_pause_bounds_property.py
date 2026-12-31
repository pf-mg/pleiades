"""Property 11 of distributed-inference-workers: a requested pause is accepted exactly from 30 minutes to 8 hours."""
from __future__ import annotations
from hypothesis import given, settings, strategies as st
from server.workers.pause import PauseError, validate_pause_duration
LOW, HIGH = 1800, 28800
_SETTINGS = settings(max_examples=200, deadline=None)
# Feature: distributed-inference-workers, Property 11: Pause bounds
# **Validates: Requirements 7.7**
def test_the_bounds_are_30_minutes_and_8_hours_inclusive():
    assert validate_pause_duration(LOW) == LOW
    assert validate_pause_duration(HIGH) == HIGH
    assert isinstance(validate_pause_duration(LOW - 1), PauseError)
    assert isinstance(validate_pause_duration(HIGH + 1), PauseError)
@_SETTINGS
@given(st.integers(min_value=-(10**12), max_value=10**12))
def test_an_integer_is_accepted_if_and_only_if_it_is_within_the_bounds(seconds):
    result = validate_pause_duration(seconds)
    if LOW <= seconds <= HIGH:
        assert result == seconds
    else:
        assert result == PauseError("invalid_pause_duration")
@_SETTINGS
@given(st.one_of(st.floats(allow_nan=True, allow_infinity=True), st.text(max_size=8), st.booleans(), st.lists(st.integers(), max_size=2)))
def test_a_value_that_is_not_an_integer_is_never_accepted(value):
    assert isinstance(validate_pause_duration(value), PauseError)
