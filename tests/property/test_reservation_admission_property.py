"""Admission with reservation, the in-flight cap and Held_Total expiry.

Property 9: ``admit_with_reservation`` is ``normal`` iff settled usage plus held total is below every limit, otherwise
it equals ``admit`` over the same totals. Property 10: the in-flight cap refuses with ``too_many_requests`` iff the
count reaches the cap; own-worker requests are exempt. Property 12: ``held_total`` sums exactly the ``held`` rows
that have not expired.

**Validates: Requirements 5.4, 5.5, 5.6, 5.7, 5.8, 5.12**
"""
from __future__ import annotations

from dataclasses import replace
from datetime import datetime, timedelta, timezone

from hypothesis import given, settings, strategies as st

from server.quotas.admission import MODE_REJECT, MODE_WAIT, NORMAL, AdmissionState, WindowState, admit
from server.quotas.reservations import (
    TOO_MANY_REQUESTS,
    ReservationRow,
    admit_with_reservation,
    held_count,
    held_total,
    holds_reservation,
    in_flight_ok,
    max_inflight_per_user,
    reservation_ttl_seconds,
)

_window = st.builds(
    WindowState,
    used=st.integers(0, 1000).map(float),
    limit=st.one_of(st.none(), st.integers(1, 1000).map(float)),
    frees_in=st.floats(min_value=0, max_value=10**6, allow_nan=False),
)
_state = st.builds(
    AdmissionState,
    windows=st.fixed_dictionaries({"5h": _window, "week": _window, "month": _window}),
    idle_hardware=st.booleans(),
    mode=st.sampled_from([MODE_REJECT, MODE_WAIT]),
    wait_seconds=st.floats(min_value=0, max_value=600, allow_nan=False),
)
_held = st.fixed_dictionaries({k: st.integers(0, 1000).map(float) for k in ("5h", "week", "month")})


@settings(max_examples=100, deadline=None)
@given(state=_state, held=_held)
def test_admission_with_reservation_matches_the_quota_rule(state, held) -> None:
    result = admit_with_reservation(state, held)
    inside = all(w.limit is None or w.used + held[k] < w.limit for k, w in state.windows.items())
    assert (result.kind == NORMAL) == inside
    combined = replace(
        state, windows={k: replace(w, used=w.used + held[k]) for k, w in state.windows.items()}
    )
    assert result == admit(combined)
    assert holds_reservation(result) == (result.kind != "reject")


@settings(max_examples=100, deadline=None)
@given(state=_state, held=_held, count=st.integers(0, 50), cap=st.integers(1, 20), own=st.booleans())
def test_in_flight_cap_blocks_independently_of_windows(state, held, count, cap, own) -> None:
    result = admit_with_reservation(state, held, held_count=count, in_flight_cap=cap, own_worker=own)
    assert in_flight_ok(count, cap) == (count < cap)
    if own:
        assert result.kind == NORMAL
        assert not holds_reservation(result, own_worker=True)
    elif count >= cap:
        assert result.kind == TOO_MANY_REQUESTS and result.retry_after == 5
        assert not holds_reservation(result)
    else:
        assert result == admit_with_reservation(state, held)


_NOW = datetime(2026, 1, 1, tzinfo=timezone.utc)
_row = st.builds(
    ReservationRow,
    user_id=st.just("u"),
    estimated_weighted_tokens=st.integers(0, 10**6).map(float),
    state=st.sampled_from(["held", "settled", "partial_settled", "released", "expired"]),
    expires_at=st.integers(-1000, 1000).map(lambda s: _NOW + timedelta(seconds=s)),
)


@settings(max_examples=100, deadline=None)
@given(rows=st.lists(_row, max_size=30))
def test_held_total_excludes_expired_and_ended_rows(rows) -> None:
    live = [r for r in rows if r.state == "held" and r.expires_at > _NOW]
    assert held_total(rows, _NOW) == sum(r.estimated_weighted_tokens for r in live)
    assert held_count(rows, _NOW) == len(live)


def test_settings_defaults_and_overrides() -> None:
    assert max_inflight_per_user({}) == 4
    assert reservation_ttl_seconds({}) == 900
    assert max_inflight_per_user({"PLEIADES_MAX_INFLIGHT_PER_USER": "7"}) == 7
    assert reservation_ttl_seconds({"PLEIADES_RESERVATION_TTL_SECONDS": "30"}) == 30
