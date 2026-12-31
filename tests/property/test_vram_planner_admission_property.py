"""Property of load admission against the VRAM_Budget (spec distributed-inference-workers)."""
from __future__ import annotations

from hypothesis import given, settings, strategies as st

from worker.cli.vram_planner import fits, vram_budget

BYTES = st.integers(min_value=0, max_value=10**12)
SIGNED = st.integers(min_value=-(10**12), max_value=10**12)


# Feature: distributed-inference-workers, Property 2: Load admission against the VRAM_Budget
# **Validates: Requirements 4.1, 5.1, 5.3, 5.4, 5.5**
@settings(max_examples=200, deadline=None)
@given(total=SIGNED, reserve=SIGNED, loaded=st.lists(BYTES, max_size=8), planned=BYTES)
def test_load_admission_matches_budget(total, reserve, loaded, planned):
    budget = vram_budget(total, reserve)
    assert budget >= 0
    allowed = fits(budget, loaded, planned)
    assert allowed == (sum(loaded) + planned <= budget)
    # The number of loaded models does not matter: a zero-size model changes nothing.
    assert fits(budget, [*loaded, 0], planned) == allowed
    assert fits(budget, [0, *loaded, 0, 0], planned) == allowed
