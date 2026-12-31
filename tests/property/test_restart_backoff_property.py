"""Restart back-off of the Llama_Server.

*For any* number of consecutive failures, the restart delay is not smaller than the delay of the previous
failure and never exceeds the configured maximum.

**Validates: Requirements 2.8**
"""
from __future__ import annotations

from hypothesis import given, settings, strategies as st

from worker.runtimes.llamacpp_args import restart_delay

BASES = st.floats(min_value=0.01, max_value=100.0, allow_nan=False, allow_infinity=False)
MAXIMA = st.floats(min_value=0.01, max_value=10_000.0, allow_nan=False, allow_infinity=False)


@settings(max_examples=200, deadline=None)
@given(failures=st.integers(min_value=0, max_value=500), base=BASES, maximum=MAXIMA)
def test_delay_is_non_decreasing_and_capped(failures, base, maximum):
    previous = restart_delay(failures, base, maximum)
    current = restart_delay(failures + 1, base, maximum)
    assert 0.0 <= previous <= maximum
    assert previous <= current <= maximum


@settings(max_examples=100, deadline=None)
@given(base=BASES, maximum=MAXIMA)
def test_delay_sequence_is_monotonic_and_reaches_the_cap(base, maximum):
    delays = [restart_delay(n, base, maximum) for n in range(0, 200)]
    assert all(a <= b for a, b in zip(delays, delays[1:]))
    assert all(d <= maximum for d in delays)
    assert delays[-1] == maximum
