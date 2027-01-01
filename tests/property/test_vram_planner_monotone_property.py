"""Property of monotone planned memory (spec distributed-inference-workers)."""
from __future__ import annotations
from hypothesis import given, settings, strategies as st
from worker.cli.vram_planner import planned_bytes
WEIGHTS = st.integers(min_value=-(10**12), max_value=10**12)
KV = st.integers(min_value=-(10**6), max_value=10**6)
COUNT = st.integers(min_value=-10, max_value=10**6)
SLOTS = st.integers(min_value=-4, max_value=64)
OVERHEAD = st.integers(min_value=-(10**10), max_value=10**10)
# Feature: distributed-inference-workers, Property 3: Planned memory is monotone
# **Validates: Requirements 5.2**
@settings(max_examples=200, deadline=None)
@given(
    weights=WEIGHTS, kv=KV, overhead=OVERHEAD,
    context=COUNT, extra_context=st.integers(min_value=0, max_value=10**6),
    slots=SLOTS, extra_slots=st.integers(min_value=0, max_value=64),
)
def test_planned_memory_is_monotone(weights, kv, overhead, context, extra_context, slots, extra_slots):
    base = planned_bytes(weights, kv, context, slots, overhead)
    assert planned_bytes(weights, kv, context + extra_context, slots, overhead) >= base
    assert planned_bytes(weights, kv, context, slots + extra_slots, overhead) >= base
    assert (
        planned_bytes(weights, kv, context + extra_context, slots + extra_slots, overhead) >= base
    )
