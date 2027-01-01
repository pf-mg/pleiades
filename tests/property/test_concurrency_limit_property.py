"""Property 19: Concurrency limit.

For any interleaving of acquire and release operations and any limit, the number of requests in flight never
exceeds the limit, an acquire on a full limiter is refused without waiting, and a release of an unheld slot
changes nothing. The same bound holds for the per-model limit of a Worker (`has_room`).

**Validates: Requirements 7.11, 15.3, 15.4**
"""
from __future__ import annotations

from hypothesis import given, settings, strategies as st

from server.backends.limiter import InFlightLimiter, has_room

OPS = st.lists(st.sampled_from(["acquire", "release"]), max_size=80)


@settings(max_examples=200, deadline=None)
@given(limit=st.integers(min_value=1, max_value=12), ops=OPS)
def test_limiter_matches_reference_model(limit: int, ops: list[str]) -> None:
    limiter = InFlightLimiter(limit)
    held = 0
    for op in ops:
        if op == "acquire":
            full = held >= limit
            assert limiter.try_acquire() is (not full)
            if not full:
                held += 1
        else:
            limiter.release()  # an unheld release must change nothing
            held = max(0, held - 1)
        assert limiter.in_flight == held
        assert 0 <= limiter.in_flight <= limit


@settings(max_examples=200, deadline=None)
@given(in_flight=st.integers(min_value=0, max_value=50), limit=st.integers(min_value=1, max_value=50))
def test_has_room_is_strict_bound(in_flight: int, limit: int) -> None:
    assert has_room(in_flight, limit) is (in_flight < limit)
    if has_room(in_flight, limit):
        assert not has_room(in_flight + 1, limit) or in_flight + 1 < limit


@settings(max_examples=100, deadline=None)
@given(limit=st.integers(min_value=1, max_value=12))
def test_full_limiter_refuses_and_empty_release_is_noop(limit: int) -> None:
    limiter = InFlightLimiter(limit)
    limiter.release()
    assert limiter.in_flight == 0
    assert all(limiter.try_acquire() for _ in range(limit))
    assert limiter.try_acquire() is False
    assert limiter.in_flight == limit
