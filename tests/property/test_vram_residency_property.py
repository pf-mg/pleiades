"""Property of resident models (spec distributed-inference-workers)."""
from __future__ import annotations

from hypothesis import given, settings, strategies as st

from worker.cli.vram_policy import decide_residency

SIZE = st.floats(min_value=0, max_value=1e12, allow_nan=False, allow_infinity=False)
IDLE = st.floats(min_value=0, max_value=1e9, allow_nan=False, allow_infinity=False)


# Feature: distributed-inference-workers, Property 6: Resident models are not unloaded by the planner
# **Validates: Requirements 3.7, 4.2, 5.6**
@settings(max_examples=200, deadline=None)
@given(size=SIZE, idle=IDLE, other_idle=IDLE, extra=SIZE)
def test_allocated_resident_model_is_never_unloaded_for_idleness(size, idle, other_idle, extra):
    # Fully in video memory (size_vram >= size) and still allocated: stays, whatever the idle time.
    decision = decide_residency(True, size, size + extra, idle)
    assert decision.unload is False
    assert decision.reason is None
    assert decision.unavailable_reason is None
    assert decide_residency(True, size, size + extra, other_idle) == decision


@settings(max_examples=200, deadline=None)
@given(allocated=st.booleans(), size=SIZE, missing=st.floats(min_value=1, max_value=1e12), idle=IDLE)
def test_offloaded_model_is_unloaded_and_unavailable(allocated, size, missing, idle):
    decision = decide_residency(allocated, size + missing, size, idle)
    assert decision.unload is True
    assert decision.reason == "offloaded"
    assert decision.unavailable_reason == "offloaded"


@settings(max_examples=200, deadline=None)
@given(size=SIZE, extra=SIZE, idle=IDLE)
def test_model_removed_from_allocation_is_unloaded(size, extra, idle):
    decision = decide_residency(False, size, size + extra, idle)
    assert decision.unload is True
    assert decision.reason == "removed_from_allocation"
    assert decision.unavailable_reason is None
