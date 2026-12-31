"""Property of the context choice (spec distributed-inference-workers)."""
from __future__ import annotations

from hypothesis import given, settings, strategies as st

from worker.cli.vram_planner import ModelFigures, choose_context, fits, planned_bytes

BYTES = st.integers(min_value=0, max_value=10**11)
FIGURES = st.builds(
    ModelFigures,
    weights=BYTES,
    kv_per_token=st.integers(min_value=0, max_value=10**6),
    overhead=st.integers(min_value=0, max_value=10**9),
)
SUPPORTED = st.lists(st.integers(min_value=-10, max_value=2**20), max_size=10)


def _fits(budget, loaded, model, slots, context):
    planned = planned_bytes(model.weights, model.kv_per_token, context, slots, model.overhead)
    return fits(budget, loaded, planned)


# Feature: distributed-inference-workers, Property 4: Context choice
# **Validates: Requirements 5.7**
@settings(max_examples=200, deadline=None)
@given(
    budget=st.integers(min_value=0, max_value=10**12),
    loaded=st.lists(BYTES, max_size=6),
    model=FIGURES,
    slots=st.integers(min_value=1, max_value=8),
    supported=SUPPORTED,
)
def test_choose_context_is_largest_fitting(budget, loaded, model, slots, supported):
    chosen = choose_context(budget, loaded, model, slots, supported)
    positive = [c for c in supported if c > 0]
    fitting = [c for c in positive if _fits(budget, loaded, model, slots, c)]
    if chosen is None:
        assert fitting == []
    else:
        assert chosen in positive
        assert _fits(budget, loaded, model, slots, chosen)
        assert chosen == max(fitting)
        # No larger supported context fits.
        assert all(not _fits(budget, loaded, model, slots, c) for c in positive if c > chosen)
