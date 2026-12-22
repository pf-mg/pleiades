"""Feature: quota-identity-hardening, Property 14: Partial charge is proportional to output actually received.

**Validates: Requirements 6.3, 6.4**
"""
from __future__ import annotations

import math

from hypothesis import given, settings, strategies as st

from server.quotas.reservations import partial_charge

estimates = st.integers(min_value=0, max_value=10**6)
received = st.integers(min_value=0, max_value=10**7)
weights = st.floats(min_value=0.0, max_value=100.0, allow_nan=False, allow_infinity=False)


@settings(max_examples=200)
@given(estimates, received, weights)
def test_equals_weighted_prompt_plus_received_estimate(prompt, n, weight):
    assert partial_charge(prompt, n, weight) == (prompt + math.ceil(n / 3)) * weight


@settings(max_examples=200)
@given(estimates, received, received, weights)
def test_non_decreasing_in_received_bytes(prompt, n, extra, weight):
    assert partial_charge(prompt, n + extra, weight) >= partial_charge(prompt, n, weight)


@settings(max_examples=100)
@given(estimates, weights)
def test_zero_bytes_is_prompt_only(prompt, weight):
    # The zero-byte case is a release in the caller; the pure function adds no output estimate.
    assert partial_charge(prompt, 0, weight) == prompt * weight
