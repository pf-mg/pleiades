"""The load plan never overfills the GPU and never unloads busy models.

"""

from __future__ import annotations

from hypothesis import given, settings, strategies as st

from worker.cli.gpu_planner import plan_load

NAMES = st.sampled_from(["a", "b", "c", "d", "e", "f", "g"])
# Whole-number sizes keep the arithmetic exact.
SIZES = st.integers(min_value=1, max_value=80).map(float)


@st.composite
def scenarios(draw):
    target = draw(NAMES)
    loaded = draw(st.dictionaries(NAMES, SIZES, max_size=7))
    busy = draw(st.sets(NAMES, max_size=7))
    usable = float(draw(st.integers(min_value=1, max_value=200)))
    required = float(draw(st.integers(min_value=1, max_value=int(usable))))  # target fits alone
    return target, loaded, busy, required, usable


@settings(max_examples=100, deadline=None)
@given(scenarios())
def test_load_plan_never_overfills_and_never_unloads_busy(scenario):
    target, loaded, busy, required, usable = scenario
    plan = plan_load(target, loaded, busy, required, usable)

    others = {n: s for n, s in loaded.items() if n != target}
    idle = {n for n in others if n not in busy}
    used = sum(others.values())

    assert not (set(plan.unload) & set(busy))
    assert set(plan.unload) <= idle
    assert len(set(plan.unload)) == len(plan.unload)

    if used + required <= usable:
        assert plan.unload == () and plan.wait is False
    elif plan.wait:
        assert plan.unload == ()
        # Only busy models stand in the way: unloading every idle model is still not enough.
        assert used - sum(others[n] for n in idle) + required > usable
    else:
        remaining = used - sum(others[n] for n in plan.unload)
        assert remaining + required <= usable
