from server.backends.aliases import (
    filter_published,
    is_denied,
    parse_deny_set,
    reconcile,
)

DENY = ("default", "gpt-*", "whisper-1")


def test_denied_and_wildcard():
    assert is_denied("GPT-4o", DENY)
    assert is_denied("default", DENY)
    assert not is_denied("real-model", DENY)


def test_groups_by_root_first_wins():
    entries = [
        {"id": "default", "root": "m1"},
        {"id": "m1-a", "root": "m1"},
        {"id": "m1-b", "root": "m1"},
        {"id": "other", "root": "m2"},
        {"id": "gpt-4o", "root": "m3"},
    ]
    assert filter_published(entries, DENY) == ["m1-a", "other"]


def test_idempotent_and_reconcile():
    entries = [{"id": "a"}, {"id": "b"}]
    first = reconcile([], entries, DENY)
    assert first.added == ("a", "b")
    second = reconcile(first.added, entries, DENY)
    assert second.added == () and second.removed == ()
    gone = reconcile(["a", "b"], [{"id": "b"}], DENY)
    assert gone.removed == ("a",)


def test_parse_deny_set():
    assert parse_deny_set("A, b*,") == ("a", "b*")
    assert parse_deny_set("") == ()
    assert "default" in parse_deny_set(None)
