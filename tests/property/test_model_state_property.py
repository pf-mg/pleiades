"""Model_State derivation.
Feature: distributed-inference-workers, Property 30: Model_State derivation
**Validates: Requirements 6.2**
"""
from __future__ import annotations
from hypothesis import given, settings, strategies as st
from server.workers.hub import derive_model_state


def _reference(loaded: bool, authorized: bool, fits: bool) -> str:
    if not fits:
        return "unavailable"
    if loaded and authorized:
        return "serving"
    if loaded:
        return "loaded"
    if authorized:
        return "authorized"
    return "installed"


@settings(max_examples=100)
@given(st.booleans(), st.booleans(), st.booleans())
def test_derivation_matches_precedence(loaded, authorized, fits):
    state = derive_model_state(loaded=loaded, authorized=authorized, fits=fits)
    assert state == _reference(loaded, authorized, fits)
    assert (state == "unavailable") == (not fits)
    assert (state == "serving") == (loaded and authorized and fits)


def test_all_combinations_cover_five_states():
    states = {
        derive_model_state(loaded=a, authorized=b, fits=c)
        for a in (False, True) for b in (False, True) for c in (False, True)
    }
    assert states == {"unavailable", "serving", "loaded", "authorized", "installed"}
