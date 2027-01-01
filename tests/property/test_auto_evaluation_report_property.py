"""Evaluation report invariants.

For any set of recorded decisions, the tier counts sum to the number of decisions, the downgraded share is between
0 and 1, and the what-if figure for a fixed tier equals the actual figure when every decision used that tier.

**Validates: Requirements 18.2, 18.3**
"""

from __future__ import annotations

import importlib.util
import math
import sys
from pathlib import Path

from hypothesis import given, settings, strategies as st

_SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "auto-evaluation-report.py"
_spec = importlib.util.spec_from_file_location("auto_evaluation_report", _SCRIPT)
report_mod = importlib.util.module_from_spec(_spec)
sys.modules[_spec.name] = report_mod
_spec.loader.exec_module(report_mod)

DecisionGroup = report_mod.DecisionGroup
build_report = report_mod.build_report

_group = st.builds(
    DecisionGroup,
    tier=st.sampled_from(report_mod.TIERS),
    downgraded=st.booleans(),
    count=st.integers(1, 500),
    weighted_tokens=st.integers(0, 10**6).map(float),
    sampled=st.booleans(),
)
_groups = st.lists(_group, max_size=30)


@settings(max_examples=200, deadline=None)
@given(groups=_groups)
def test_counts_sum_and_share_in_range(groups):
    rep = build_report(groups)
    total = sum(g.count for g in groups)
    assert rep["decisions"] == total
    assert sum(r["decisions"] for r in rep["tiers"]) == total
    assert 0.0 <= rep["downgraded_share"] <= 1.0
    assert rep["downgraded"] == sum(g.count for g in groups if g.downgraded)
    if total:
        assert math.isclose(sum(r["share"] for r in rep["tiers"]), 1.0, rel_tol=1e-9)


@settings(max_examples=200, deadline=None)
@given(
    tier=st.sampled_from(report_mod.TIERS),
    parts=st.lists(
        st.tuples(st.booleans(), st.integers(1, 500), st.integers(0, 10**6).map(float)),
        min_size=1,
        max_size=15,
    ),
)
def test_fixed_tier_what_if_equals_actual_when_all_used_that_tier(tier, parts):
    groups = [DecisionGroup(tier, down, n, tok) for down, n, tok in parts]
    row = next(r for r in build_report(groups)["tiers"] if r["tier"] == tier)
    assert math.isclose(row["what_if_weighted_tokens"], row["actual_weighted_tokens"], rel_tol=1e-9, abs_tol=1e-6)
    if row["actual_weighted_tokens"]:
        assert math.isclose(row["queue_pressure_factor"], 1.0, rel_tol=1e-9)
