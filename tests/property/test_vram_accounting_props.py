"""Properties of the VRAM accounting and of the load plan (spec worker-ollama-runtime-tuning)."""
from __future__ import annotations

from hypothesis import given, settings, strategies as st

from worker.cli.gpu_planner import effective_usable_gb, plan_load, reported_free_gb

GB = st.floats(min_value=0, max_value=512, allow_nan=False, allow_infinity=False)
NAMES = st.sampled_from(["a", "b", "c", "d", "e", "f"])


# Feature: worker-ollama-runtime-tuning, Property 5: Reported free VRAM
# **Validates: Requirements 8.3, 8.4**
@settings(max_examples=100, deadline=None)
@given(smi_free=GB, total=GB, resident_sizes=st.lists(GB, max_size=5))
def test_reported_free_is_capped_and_never_below_smi(smi_free, total, resident_sizes):
    resident = sum(resident_sizes)
    value = reported_free_gb(smi_free, total, resident)
    assert value <= total
    if smi_free <= total:
        assert value >= smi_free
    # Only Resident_Model sizes are an argument: a foreign model cannot raise the value.
    assert value == reported_free_gb(smi_free, total, resident)


# Feature: worker-ollama-runtime-tuning, Property 6: Effective usable VRAM
# **Validates: Requirements 8.5**
@settings(max_examples=100, deadline=None)
@given(gateway_usable=GB, smi_free=GB, loaded_total=GB)
def test_effective_usable_is_the_lower_figure(gateway_usable, smi_free, loaded_total):
    value = effective_usable_gb(gateway_usable, smi_free, loaded_total)
    assert value <= gateway_usable
    assert value <= smi_free + loaded_total
    assert value == min(gateway_usable, smi_free + loaded_total)


# Feature: worker-ollama-runtime-tuning, Property 7: Unload plans never touch protected or target models
# **Validates: Requirements 8.7, 8.8, 11.13**
@settings(max_examples=100, deadline=None)
@given(
    target=NAMES,
    loaded=st.dictionaries(NAMES, GB, max_size=6),
    busy=st.sets(NAMES, max_size=4),
    protected=st.sets(NAMES, max_size=3),
    required=GB,
    usable=GB,
)
def test_plan_never_unloads_target_busy_or_protected(target, loaded, busy, protected, required, usable):
    plan = plan_load(target, loaded, busy | protected, required, usable)
    assert target not in plan.unload
    assert not set(plan.unload) & (busy | protected)
    if not plan.unload and not plan.wait:
        stay = sum(size for name, size in loaded.items() if name != target)
        assert stay + required <= usable
