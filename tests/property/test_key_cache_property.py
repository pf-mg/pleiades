"""The key cache never stores the key and honors the expiration.


Whatever the keys, the TTL and the sequence of clock moves, the cache holds only
``sha256(key)`` (the plain key is not in any stored string), returns an identity before
the TTL runs out and nothing at or after it, and does not cache anything when the TTL is 0.
"""

from __future__ import annotations

from hypothesis import given, settings, strategies as st

from server.auth.key_status import Identity, KeyCache, hash_key

# The ``pld_`` prefix guarantees the key is never a substring of a hex digest by chance.
_KEY = st.text(alphabet="abcdefghijklmnopqrstuvwxyzABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789_-", min_size=4, max_size=40).map(
    lambda text: "pld_" + text
)
_IDENTITY = st.builds(
    lambda local: Identity(email=f"{local}@example.test"),
    st.text(alphabet="abcdefghijklmnopqrstuvwxyz", min_size=1, max_size=8),
)


class _Clock:
    def __init__(self) -> None:
        self.now = 1000.0

    def __call__(self) -> float:
        return self.now


def _stored_strings(cache: KeyCache) -> list[str]:
    strings: list[str] = []
    for digest, (identity, _) in cache._entries.items():
        strings.append(digest)
        strings.append(repr(identity))
    return strings


@settings(max_examples=100, deadline=None)
@given(
    keys=st.lists(_KEY, min_size=1, max_size=8, unique=True),
    identity=_IDENTITY,
    ttl=st.integers(min_value=1, max_value=3600),
    elapsed=st.integers(min_value=0, max_value=7200),
)
def test_cache_stores_only_hash_and_expires(keys, identity, ttl, elapsed):
    clock = _Clock()
    cache = KeyCache(ttl, clock=clock)
    for key in keys:
        cache.put(key, identity)

    stored = _stored_strings(cache)
    for key in keys:
        assert hash_key(key) in cache._entries
        assert all(key not in text for text in stored)

    clock.now += elapsed
    for key in keys:
        result = cache.get(key)
        if elapsed < ttl:
            assert result == identity
        else:
            assert result is None
    if elapsed >= ttl:
        assert len(cache) == 0


@settings(max_examples=100, deadline=None)
@given(key=_KEY, identity=_IDENTITY)
def test_zero_ttl_caches_nothing(key, identity):
    cache = KeyCache(0, clock=_Clock())
    cache.put(key, identity)
    assert len(cache) == 0
    assert cache.get(key) is None


@settings(max_examples=100, deadline=None)
@given(keys=st.lists(_KEY, min_size=1, max_size=20, unique=True), identity=_IDENTITY, limit=st.integers(1, 5))
def test_cache_respects_max_entries_without_storing_keys(keys, identity, limit):
    cache = KeyCache(60, max_entries=limit, clock=_Clock())
    for key in keys:
        cache.put(key, identity)
    assert len(cache) <= limit
    assert all(key not in text for key in keys for text in _stored_strings(cache))


def _entry(user_id, local):
    return Identity(email=f"{local}@example.test", user_id=user_id)


@settings(max_examples=100, deadline=None)
@given(
    owners=st.lists(st.integers(0, 3), min_size=1, max_size=15),
    target=st.integers(0, 4),
)
def test_drop_user_removes_only_that_user(owners, target):
    """**Validates: Requirements 9.3, 9.4**"""
    cache = KeyCache(60, clock=_Clock())
    keys = [f"pld_key{i}" for i in range(len(owners))]
    for key, owner in zip(keys, owners):
        cache.put(key, _entry(f"user-{owner}", f"u{owner}"))
    before = {k: cache.get(k) for k in keys}
    removed = cache.drop_user(f"user-{target}")
    assert removed == sum(1 for o in owners if o == target)
    for key, owner in zip(keys, owners):
        if owner == target:
            assert cache.get(key) is None
        else:
            assert cache.get(key) == before[key]
    assert cache.drop_user(f"user-{target}") == 0
    assert set(cache._by_user) == {f"user-{o}" for o in owners if o != target}
