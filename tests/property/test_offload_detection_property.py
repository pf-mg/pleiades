"""Offload detection.

"""

from __future__ import annotations

from hypothesis import given, settings, strategies as st

from worker.cli.gpu_planner import is_offloaded, residency

SIZE = st.floats(min_value=1.0, max_value=1e12, allow_nan=False, allow_infinity=False)
VRAM = st.floats(min_value=0.0, max_value=1e12, allow_nan=False, allow_infinity=False)


@settings(max_examples=100, deadline=None)
@given(SIZE, VRAM)
def test_offloaded_exactly_when_vram_below_size(size, size_vram):
    assert is_offloaded(size, size_vram) is (size_vram < size)


@settings(max_examples=100, deadline=None)
@given(SIZE, VRAM)
def test_residency_is_vram_over_size_within_unit_interval(size, size_vram):
    value = residency(size, size_vram)
    assert 0.0 <= value <= 1.0
    assert value == min(1.0, size_vram / size)
    if size_vram < size:
        assert value < 1.0 or size_vram / size == 1.0  # rounding can only reach 1.0 at the boundary
    else:
        assert value == 1.0
