"""Unit tests for the pure partition of the identity migration (Requirements 4.3, 4.5-4.8)."""
from __future__ import annotations

import pytest

from server.identity.migration import normalize_identity_map, partition_rows

AT = "@"
ANA = "ana" + AT + "example.com"
ANA_OLD = "ana.antiga" + AT + "example.com"
BIA = "bia" + AT + "example.com"
UID_ANA = "0f8fad5b-d9cb-469f-a165-70867728950e"
UID_BIA = "7c9e6679-7425-40de-944b-e07fc1f90ae7"


def _email(row: dict) -> str:
    return row["email"]


def test_rows_resolve_by_lowercase_email_and_old_email_maps_to_same_user():
    identity_map = normalize_identity_map({ANA: UID_ANA, ANA_OLD: UID_ANA, BIA: UID_BIA})
    rows = [{"id": 1, "email": " ANA" + AT + "Example.com "}, {"id": 2, "email": ANA_OLD}, {"id": 3, "email": BIA}]
    result = partition_rows(rows, identity_map, _email)
    assert [(r["id"], uid) for r, uid in result.resolved] == [(1, UID_ANA), (2, UID_ANA), (3, UID_BIA)]
    assert result.unresolved == ()


def test_unknown_email_is_unresolved_and_order_is_kept():
    identity_map = normalize_identity_map({ANA: UID_ANA})
    rows = [{"id": 1, "email": "x" + AT + "example.com"}, {"id": 2, "email": ANA}, {"id": 3, "email": BIA}]
    result = partition_rows(rows, identity_map, _email)
    assert [r["id"] for r, _ in result.resolved] == [2]
    assert [r["id"] for r in result.unresolved] == [1, 3]


def test_empty_map_leaves_every_row_unresolved():
    rows = [{"email": ANA}]
    assert partition_rows(rows, {}, _email).unresolved == tuple(rows)


def test_map_normalizes_keys_and_user_ids():
    assert normalize_identity_map({" ANA" + AT + "EXAMPLE.COM": UID_ANA.upper()}) == {ANA: UID_ANA}


@pytest.mark.parametrize(
    "raw",
    [
        {ANA: "not-a-uuid"},
        {ANA: "{" + UID_ANA + "}"},
        {ANA: UID_ANA.replace("-", "")},
        {"  ": UID_ANA},
        {ANA: UID_ANA, ANA.upper(): UID_BIA},
    ],
)
def test_map_rejects_bad_entries(raw):
    with pytest.raises(ValueError):
        normalize_identity_map(raw)


def test_same_email_twice_with_same_user_id_is_accepted():
    assert normalize_identity_map({ANA: UID_ANA, ANA.upper(): UID_ANA}) == {ANA: UID_ANA}
