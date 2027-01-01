"""Backend model publication.

Feature: distributed-inference-workers, Property 18: Backend model publication
**Validates: Requirements 14.4, 14.5, 14.6**
"""
from __future__ import annotations

from hypothesis import given, settings, strategies as st

from server.backends.aliases import filter_published, is_denied, reconcile

_ids = st.sampled_from(
    ["m-a", "m-b", "m-c", "m-d", "default", "llm", "gpt-4o", "gpt-x", "whisper-1", "ocr"]
)
_roots = st.one_of(st.none(), st.sampled_from(["r1", "r2", "r3", "m-a", "m-b"]))
_entry = st.builds(
    lambda i, r: {"id": i} if r is None else {"id": i, "root": r}, _ids, _roots
)
_entries = st.lists(_entry, max_size=12)
_deny = st.lists(
    st.sampled_from(["default", "llm", "ocr", "gpt-*", "whisper-1", "m-d", "r*"]),
    max_size=5,
)


def _root(entry: dict) -> str:
    return entry.get("root") or entry["id"]


@settings(max_examples=200)
@given(_entries, _deny)
def test_published_is_filtered_subset_one_per_root(entries, deny):
    published = filter_published(entries, deny)
    reported = {e["id"] for e in entries}
    assert set(published) <= reported
    assert not any(is_denied(n, deny) for n in published)
    assert len(published) == len(set(published))
    roots = {}
    for e in entries:
        roots.setdefault(e["id"], set()).add(_root(e))
    # at most one published name per root (using the first listing of each id)
    first_root = {}
    for e in entries:
        first_root.setdefault(e["id"], _root(e))
    published_roots = [first_root[n] for n in published]
    assert len(published_roots) == len(set(published_roots))
    # every non-denied root is represented
    expected_roots = {first_root[i] for i in first_root if not is_denied(i, deny)}
    assert set(published_roots) == expected_roots


@settings(max_examples=200)
@given(_entries, _deny, st.lists(_ids, max_size=6))
def test_reconcile_equals_filtered_set_and_is_idempotent(entries, deny, known):
    wanted = filter_published(entries, deny)
    r = reconcile(known, entries, deny)
    assert set(r.added) | set(r.kept) == set(wanted)
    assert not set(r.added) & set(known)
    assert set(r.kept) <= set(known)
    assert set(r.removed) == set(known) - set(wanted)
    # a model absent from the list is not published
    absent = set(known) - {e["id"] for e in entries}
    assert not absent & (set(r.added) | set(r.kept))
    # synchronizing twice with the same list changes nothing
    again = reconcile(wanted, entries, deny)
    assert again.added == () and again.removed == ()
    assert list(again.kept) == wanted
