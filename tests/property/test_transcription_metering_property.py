"""Transcription metering: seconds to Weighted_Tokens.
Feature: distributed-inference-workers, Property 26: Transcription metering
**Validates: Requirements 20.4**
"""
from __future__ import annotations

import math

from hypothesis import given, settings, strategies as st

from server.backends.transcribe_meter import (
    estimate_seconds,
    estimate_weighted_tokens,
    seconds_to_weighted_tokens,
)

_seconds = st.floats(min_value=0, max_value=1e6, allow_nan=False, allow_infinity=False)
_rate = st.floats(min_value=1e-3, max_value=1e3, allow_nan=False, allow_infinity=False)
_bytes = st.integers(0, 10**9)
_bps = st.floats(min_value=1, max_value=1e6, allow_nan=False, allow_infinity=False)


@settings(max_examples=100)
@given(seconds=st.floats(allow_nan=True, allow_infinity=True), rate=_rate)
def test_never_negative(seconds, rate):
    assert seconds_to_weighted_tokens(seconds, rate) >= 0


@settings(max_examples=100)
@given(a=_seconds, b=_seconds, rate=_rate)
def test_never_decreases_as_duration_grows(a, b, rate):
    lo, hi = sorted((a, b))
    assert seconds_to_weighted_tokens(lo, rate) <= seconds_to_weighted_tokens(hi, rate)


@settings(max_examples=100)
@given(seconds=_seconds, rate=_rate)
def test_is_duration_times_rate_rounded_up(seconds, rate):
    tokens = seconds_to_weighted_tokens(seconds, rate)
    if seconds <= 0:
        assert tokens == 0
    else:
        assert tokens == math.ceil(seconds * rate)
        assert seconds * rate <= tokens <= seconds * rate + 1


@settings(max_examples=100)
@given(size=_bytes, floor_bps=_bps, factor=st.floats(min_value=1, max_value=100), rate=_rate)
def test_admission_estimate_is_upper_bound(size, floor_bps, factor, rate):
    """A real file has a bitrate at or above the floor, so its duration is at most the estimate."""
    real_bps = floor_bps * factor
    actual_seconds = size / real_bps
    estimate = estimate_seconds(size, floor_bps)
    assert estimate >= 0
    assert estimate >= actual_seconds
    assert seconds_to_weighted_tokens(estimate, rate) >= seconds_to_weighted_tokens(actual_seconds, rate)


@settings(max_examples=100)
@given(a=_bytes, b=_bytes)
def test_estimate_does_not_decrease_with_size(a, b):
    lo, hi = sorted((a, b))
    env = {"PLEIADES_STT_TOKENS_PER_SECOND": "10", "PLEIADES_STT_MIN_BYTES_PER_SECOND": "4000"}
    assert 0 <= estimate_weighted_tokens(lo, env) <= estimate_weighted_tokens(hi, env)
