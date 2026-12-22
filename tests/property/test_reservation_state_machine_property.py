"""Feature: quota-identity-hardening, Property 11: A reservation is settled, partially settled, released, or expired at most once.
**Validates: Requirements 5.9, 5.10, 5.11, 5.16, 6.4, 6.6**
"""
from __future__ import annotations
from datetime import datetime, timedelta, timezone
from hypothesis import given, settings, strategies as st
from server.quotas.reservations import (
    HELD,
    ReservationRow,
    expire_reservation,
    held_total,
    release_reservation,
    settle_reservation,
)
NOW = datetime(2025, 1, 1, tzinfo=timezone.utc)
ops = st.sampled_from(["settle", "partial", "release", "expire"])
def _apply(row, op):
    if op == "settle":
        return settle_reservation(row)
    if op == "partial":
        return settle_reservation(row, partial=True)
    if op == "release":
        return release_reservation(row)
    return expire_reservation(row, NOW + timedelta(seconds=10))
@settings(max_examples=200)
@given(st.lists(ops, min_size=1, max_size=12), st.floats(min_value=0, max_value=1e6, allow_nan=False))
def test_exactly_one_operation_leaves_held(sequence, estimate):
    row = ReservationRow("u", estimate, HELD, NOW + timedelta(seconds=5))
    winners = []
    for op in sequence:
        new = _apply(row, op)
        if new is not None:
            winners.append((op, new.state))
            row = new
    assert len(winners) == 1
    assert row.state != HELD
    assert held_total([row], NOW) == 0
@settings(max_examples=100)
@given(ops, st.sampled_from(["settled", "partial_settled", "released", "expired"]))
def test_non_held_row_is_never_changed(op, state):
    row = ReservationRow("u", 1.0, state, NOW + timedelta(seconds=5))
    assert _apply(row, op) is None
