"""Identity map resolution partitions rows deterministically and idempotently.

Feature: quota-identity-hardening, Property 7: Identity map resolution partitions rows deterministically and idempotently
**Validates: Requirements 4.3, 4.5, 4.6, 4.7, 4.8, 4.11**
"""
from __future__ import annotations

import uuid

from hypothesis import given, settings, strategies as st

from server.identity.migration import normalize_email, partition_rows

AT = "@"
_emails = st.builds(
    lambda local, domain: local + AT + domain,
    st.text(alphabet="abcAB.", min_size=1, max_size=4),
    st.sampled_from(["example.com", "Example.COM", "corp.org"]),
)
_user_ids = st.uuids().map(str)
# Small pools so rows and map keys collide often, and several e-mails share one User_Id (old e-mail, 4.8).
_maps = st.dictionaries(
    _emails.map(normalize_email), st.sampled_from([str(uuid.UUID(int=i)) for i in range(1, 4)]) | _user_ids,
    max_size=6,
)
_rows = st.lists(st.tuples(st.integers(0, 10_000), _emails | st.just(" ABC" + AT + "Corp.org ")), max_size=20)


def _email(row: tuple[int, str]) -> str:
    return row[1]


@settings(max_examples=200)
@given(_rows, _maps)
def test_partition_is_exact_deterministic_and_idempotent(rows, identity_map):
    result = partition_rows(rows, identity_map, _email)

    # Every row is in exactly one set, in input order within each set.
    resolved_rows = [row for row, _ in result.resolved]
    assert len(resolved_rows) + len(result.unresolved) == len(rows)
    assert sorted(resolved_rows + list(result.unresolved)) == sorted(rows)
    assert resolved_rows == [r for r in rows if normalize_email(r[1]) in identity_map]
    assert list(result.unresolved) == [r for r in rows if normalize_email(r[1]) not in identity_map]

    # A resolved row gets exactly map[lowercase e-mail].
    for row, user_id in result.resolved:
        assert user_id == identity_map[normalize_email(row[1])]

    # Same input, same answer; re-partitioning the resolved output gives the same assignment.
    assert partition_rows(rows, identity_map, _email) == result
    again = partition_rows(resolved_rows, identity_map, _email)
    assert again.resolved == result.resolved
    assert again.unresolved == ()
