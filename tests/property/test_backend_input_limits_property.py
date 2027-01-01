"""Input size limits: a request is rejected iff the estimate exceeds the limit.

Feature: distributed-inference-workers, Property 21: Input size limits

**Validates: Requirements 15.11, 19.4, 20.3**
"""

from __future__ import annotations

import pytest
from hypothesis import given, settings, strategies as st

from server.backends.limits import (
    InputTooLargeError,
    check_audio_bytes,
    check_input_tokens,
    enforce_audio_bytes,
    enforce_input_tokens,
    exceeds,
)

_size = st.integers(0, 10_000_000)
_limit = st.one_of(st.none(), st.integers(1, 10_000_000))

_CASES = [
    (check_input_tokens, enforce_input_tokens, "input_tokens"),
    (check_audio_bytes, enforce_audio_bytes, "audio_bytes"),
]


@pytest.mark.parametrize(("check", "enforce", "kind"), _CASES)
@settings(max_examples=200, deadline=None)
@given(estimate=_size, limit=_limit)
def test_rejected_iff_estimate_exceeds_limit(check, enforce, kind, estimate, limit):
    expected = limit is not None and estimate > limit
    assert exceeds(estimate, limit) is expected

    result = check(estimate, limit)
    assert result.ok is (not expected)
    assert result.kind == kind

    # The supplier is called only if enforce returns without raising.
    supplier_calls: list[int] = []
    try:
        enforce(estimate, limit)
    except InputTooLargeError as exc:
        assert expected
        assert exc.status_code == 400
        assert (exc.kind, exc.estimate, exc.limit) == (kind, estimate, limit)
    else:
        assert not expected
        supplier_calls.append(estimate)
    assert bool(supplier_calls) is (not expected)


@pytest.mark.parametrize(("check", "enforce", "kind"), _CASES)
@given(limit=st.integers(1, 10_000_000))
def test_boundary_equal_to_limit_is_accepted(check, enforce, kind, limit):
    assert check(limit, limit).ok
    enforce(limit, limit)
    assert not check(limit + 1, limit).ok
    with pytest.raises(InputTooLargeError):
        enforce(limit + 1, limit)
