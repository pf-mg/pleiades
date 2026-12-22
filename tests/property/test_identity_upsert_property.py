"""Identity snapshot write is throttled by time and forced by change.

Feature: quota-identity-hardening, Property 3: Identity snapshot write is throttled by time and forced by change
**Validates: Requirements 1.7, 8.6**
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from hypothesis import given, settings, strategies as st

from server.identity.records import MemoryIdentityStore, should_write

_T0 = datetime(2025, 1, 1, tzinfo=timezone.utc)
_users = st.sampled_from(["u1", "u2", "u3"])
_emails = st.sampled_from(["label-a", "label-b", "label-c"])
_steps = st.lists(
    st.tuples(_users, _emails, st.integers(min_value=0, max_value=150)), min_size=1, max_size=40
)


@settings(max_examples=200)
@given(_steps)
def test_write_iff_new_changed_or_elapsed(steps):
    store = MemoryIdentityStore()
    last: dict[str, tuple[datetime, str]] = {}
    clock = _T0
    for user, email, delta in steps:
        clock += timedelta(seconds=delta)
        expected = (
            user not in last
            or clock - last[user][0] >= timedelta(seconds=60)
            or email != last[user][1]
        )
        assert store.upsert(user, email, clock) is expected
        if expected:
            last[user] = (clock, email)
        record = store.get(user)
        assert record.email == last[user][1]
        assert record.last_seen_at == last[user][0]


def test_examples():
    store = MemoryIdentityStore()
    assert store.upsert("u", "label-a", _T0)
    assert not store.upsert("u", "label-a", _T0 + timedelta(seconds=59))
    assert store.upsert("u", "label-a", _T0 + timedelta(seconds=60))
    assert store.upsert("u", "label-b", _T0 + timedelta(seconds=61))
    assert store.get("u").first_seen_at == _T0
    assert should_write(None, None, "label-a", _T0)
    rows, total = store.list_page(1, 10)
    assert total == 1 and rows[0].email == "label-b"
    assert store.search("LABEL-B") == rows
