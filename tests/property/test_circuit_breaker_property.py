"""Property 20: circuit breaker.
*For any* sequence of successes, failures and clock advances, the instance becomes ``unavailable`` after the
configured number of failures inside the window, stays unavailable until a probe succeeds, and becomes
``available`` again after one successful probe.

**Validates: Requirements 15.6, 15.7**
"""
from __future__ import annotations

from hypothesis import given, settings, strategies as st

from server.backends.health import AVAILABLE, UNAVAILABLE, CircuitBreaker


class Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


OPS = st.one_of(
    st.just(("fail", 0)),
    st.just(("success", 0)),
    st.tuples(st.just("advance"), st.integers(min_value=0, max_value=90)),
    st.tuples(st.just("probe"), st.sampled_from([0, 1])),
)


@settings(max_examples=200, deadline=None)
@given(
    failures=st.integers(min_value=1, max_value=5),
    window=st.integers(min_value=1, max_value=60),
    probe_every=st.integers(min_value=1, max_value=60),
    ops=st.lists(OPS, max_size=60),
)
def test_breaker_follows_the_reference_model(failures, window, probe_every, ops):
    clock = Clock()
    breaker = CircuitBreaker(failures=failures, window_seconds=window, probe_seconds=probe_every, clock=clock)
    # reference model
    open_ = False
    opened_at = 0.0
    times: list[float] = []

    for op, arg in ops:
        if op == "advance":
            clock.now += arg
        elif op == "success":
            breaker.record_success()  # a call success never changes the state
        elif op == "fail":
            breaker.record_failure()
            if not open_:
                times.append(clock.now)
                times = [t for t in times if clock.now - t < window]
                if len(times) >= failures:
                    open_, opened_at, times = True, clock.now, []
        else:  # probe: only starts when due; a result then closes or reopens
            if open_ and clock.now - opened_at >= probe_every:
                assert breaker.begin_probe() is True
                assert breaker.status == UNAVAILABLE
                breaker.record_probe(bool(arg))
                if arg:
                    open_, times = False, []
                else:
                    opened_at = clock.now
            else:
                assert breaker.begin_probe() is False
        assert breaker.status == (UNAVAILABLE if open_ else AVAILABLE)
        assert breaker.available is (not open_)


@settings(max_examples=100, deadline=None)
@given(failures=st.integers(min_value=1, max_value=6), idle=st.integers(min_value=0, max_value=500))
def test_unavailable_until_probe_succeeds(failures, idle):
    clock = Clock()
    breaker = CircuitBreaker(failures=failures, window_seconds=60, probe_seconds=30, clock=clock)
    for _ in range(failures):
        breaker.record_failure()
    assert breaker.status == UNAVAILABLE
    clock.now += idle
    breaker.record_success()
    assert breaker.status == UNAVAILABLE  # time and call successes alone do not restore it
    if breaker.begin_probe():
        breaker.record_probe(False)
        assert breaker.status == UNAVAILABLE
        clock.now += 30
        assert breaker.begin_probe()
    else:
        clock.now += 30
        assert breaker.begin_probe()
    breaker.record_probe(True)
    assert breaker.status == AVAILABLE
