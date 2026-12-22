"""Property 18: effective cache TTL never exceeds the key's remaining lifetime.

**Validates: Requirements 9.6**
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

from hypothesis import given, settings, strategies as st

from server.auth.key_status import effective_ttl

_instants = st.datetimes(
    min_value=datetime(2000, 1, 1), max_value=datetime(2100, 1, 1), timezones=st.just(timezone.utc)
)
_configured = st.floats(min_value=0, max_value=86400, allow_nan=False, allow_infinity=False)


@settings(max_examples=200)
@given(configured=_configured, now=_instants, offset=st.integers(-10**7, 10**7))
def test_effective_ttl_is_min_of_configured_and_remaining(configured, now, offset):
    expires_at = now + timedelta(seconds=offset)
    result = effective_ttl(configured, expires_at, now)
    assert result == min(configured, max(0.0, float(offset)))
    assert 0 <= result <= configured
    assert result <= max(0.0, (expires_at - now).total_seconds())


@settings(max_examples=100)
@given(configured=_configured, now=_instants)
def test_effective_ttl_without_expiry_is_configured(configured, now):
    assert effective_ttl(configured, None, now) == configured
