"""Feature: quota-identity-hardening, Property 8: Token estimate is deterministic, monotonic and non-negative.

**Validates: Requirements 5.1, 5.2, 5.3**
"""
from __future__ import annotations

import math

import pytest
from hypothesis import given, settings, strategies as st

from server.quotas.reservations import (
    default_output_tokens,
    estimate_tokens,
    estimated_weighted_tokens,
    max_output_tokens,
)

sizes = st.integers(min_value=0, max_value=10**7)
maybe_max = st.one_of(st.none(), st.integers(min_value=0, max_value=100_000))
defaults = st.integers(min_value=1, max_value=20_000)
caps = st.integers(min_value=1, max_value=20_000)


@settings(max_examples=200)
@given(sizes, sizes, maybe_max, defaults, caps)
def test_deterministic_non_negative_and_formula(m, t, mt, default, cap):
    a = estimate_tokens(m, t, mt, default_output=default, output_cap=cap)
    assert a == estimate_tokens(m, t, mt, default_output=default, output_cap=cap)
    assert a >= 0
    output = default if mt is None else mt
    assert a == math.ceil((m + t) / 3) + min(output, cap)


@settings(max_examples=200)
@given(sizes, sizes, sizes, maybe_max, defaults, caps)
def test_non_decreasing_in_prompt_bytes(m, extra, t, mt, default, cap):
    low = estimate_tokens(m, t, mt, default_output=default, output_cap=cap)
    assert estimate_tokens(m + extra, t, mt, default_output=default, output_cap=cap) >= low
    assert estimate_tokens(m, t + extra, mt, default_output=default, output_cap=cap) >= low


@settings(max_examples=200)
@given(sizes, sizes, st.integers(0, 100_000), st.integers(0, 100_000), defaults, caps)
def test_non_decreasing_in_max_tokens(m, t, a, b, default, cap):
    lo, hi = sorted((a, b))
    assert estimate_tokens(m, t, hi, default_output=default, output_cap=cap) >= estimate_tokens(
        m, t, lo, default_output=default, output_cap=cap
    )


@settings(max_examples=200)
@given(st.integers(0, 10**7), st.floats(min_value=0, max_value=1000, allow_nan=False))
def test_weighted_is_estimate_times_weight(estimate, weight):
    assert estimated_weighted_tokens(estimate, weight) == estimate * weight
    assert estimated_weighted_tokens(estimate, weight) >= 0


def test_settings_defaults_and_overrides():
    assert default_output_tokens({}) == 2048
    assert max_output_tokens({}) == 8192
    assert default_output_tokens({"PLEIADES_RESERVATION_DEFAULT_OUTPUT_TOKENS": "100"}) == 100
    assert max_output_tokens({"PLEIADES_RESERVATION_MAX_OUTPUT_TOKENS": "500"}) == 500
    with pytest.raises(ValueError):
        max_output_tokens({"PLEIADES_RESERVATION_MAX_OUTPUT_TOKENS": "0"})
    with pytest.raises(ValueError):
        default_output_tokens({"PLEIADES_RESERVATION_DEFAULT_OUTPUT_TOKENS": "abc"})
