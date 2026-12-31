"""Property of request admission against the loaded context (spec distributed-inference-workers)."""
from __future__ import annotations
from hypothesis import given, settings, strategies as st
from worker.cli.vram_planner import CONTEXT_TOO_LARGE, admit_request, next_context_after_failure
TOKENS = st.integers(min_value=0, max_value=10**7)
# Feature: distributed-inference-workers, Property 5: Request admission against the loaded context
# **Validates: Requirements 5.9**
@settings(max_examples=200, deadline=None)
@given(loaded_context=TOKENS, request_tokens=TOKENS)
def test_request_admitted_iff_it_fits_loaded_context(loaded_context, request_tokens):
    result = admit_request(loaded_context, request_tokens)
    assert result.admitted == (request_tokens <= loaded_context)
    # A rejection always carries the same error, an admission carries none (the request is never shortened).
    assert result.error == (None if result.admitted else CONTEXT_TOO_LARGE)
    # The boundary is exact.
    assert admit_request(loaded_context, loaded_context).admitted
    assert not admit_request(loaded_context, loaded_context + 1).admitted
@settings(max_examples=200, deadline=None)
@given(context=st.integers(min_value=1, max_value=10**7), floor=st.integers(min_value=1, max_value=10**7))
def test_next_context_after_failure_is_smaller_and_not_below_floor(context, floor):
    smaller = next_context_after_failure(context, floor)
    if smaller is not None:
        assert floor <= smaller < context
        assert smaller > 0
