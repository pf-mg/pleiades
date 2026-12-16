"""Fit status and allocation check.

`fit_status` returns `unknown_vram` when the profile has no valid figure for the runtime,
`too_large` when the worker has no GPU or the figure exceeds the Usable_VRAM, and `fits` exactly when the
figure is at most the Usable_VRAM; the result always carries the required and usable VRAM.


`check_allocation` accepts exactly when every model has a VRAM figure, every Ollama model fits
alone, and the vLLM models together plus the largest Ollama model fit the Usable_VRAM.

"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Optional

from hypothesis import given, settings, strategies as st

from server.governance.allocation import Gpu, WorkerHardware
from server.governance.fit import (
    FITS,
    NO_GPU_REASON,
    TOO_LARGE,
    UNKNOWN_VRAM,
    AllocationItem,
    check_allocation,
    fit_status,
)

RUNTIMES = ["ollama", "vllm"]
QUANTS = ["q4", "q8"]


@dataclass
class Profile:
    vram_gb: dict
    quantization: Optional[str] = None


gb = st.integers(min_value=0, max_value=200).map(float) | st.floats(
    min_value=0, max_value=200, allow_nan=False, allow_infinity=False
)

# Figures that are valid, invalid, or per-quantization maps.
figure = st.one_of(
    gb,
    st.dictionaries(st.sampled_from(QUANTS), gb | st.just("x"), max_size=2),
    st.floats(max_value=-0.001, min_value=-50, allow_nan=False),
    st.booleans(),
    st.text(max_size=3),
    st.none(),
)

profiles = st.builds(
    Profile,
    vram_gb=st.dictionaries(st.sampled_from(RUNTIMES), figure, max_size=2),
    quantization=st.none() | st.sampled_from(QUANTS),
)

gpus = st.builds(
    Gpu,
    name=st.just("gpu"),
    vram_total_gb=st.integers(0, 80).map(float),
    vram_free_gb=st.just(0.0),
)
hardware = st.builds(
    WorkerHardware,
    worker_id=st.just("w"),
    gpus=st.lists(gpus, max_size=3).map(tuple),
)
reserve = st.integers(0, 4).map(float)


def expected_figure(profile: Optional[Profile], runtime: str) -> Optional[float]:
    """Independent restatement of 'valid VRAM figure'."""
    if profile is None:
        return None
    value: Any = profile.vram_gb.get(runtime)
    if isinstance(value, dict):
        value = value.get(profile.quantization or "")
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0:
        return None
    return float(value)


@settings(max_examples=100, deadline=None)
@given(
    profile=st.none() | profiles,
    runtime=st.sampled_from(RUNTIMES),
    hw=hardware,
    reserve_gb=reserve,
)
def test_fit_status_matches_vram_rule(profile, runtime, hw, reserve_gb):
    result = fit_status(profile, runtime, hw, reserve_gb)
    need = expected_figure(profile, runtime)
    usable = hw.usable_gb(reserve_gb) if hw.gpus else 0.0

    assert result.usable_gb == usable
    assert result.required_gb == need
    if not hw.gpus:
        assert result.status == TOO_LARGE
        assert result.reason == NO_GPU_REASON
    elif need is None:
        assert result.status == UNKNOWN_VRAM
        assert result.reason
    elif need <= usable:
        assert result.status == FITS
    else:
        assert result.status == TOO_LARGE
        assert result.reason


def test_fit_status_examples():
    hw = WorkerHardware("w", (Gpu("g", 12.0, 12.0),))
    assert fit_status(Profile({"ollama": 12.0}), "ollama", hw).status == FITS
    assert fit_status(Profile({"ollama": 12.5}), "ollama", hw).status == TOO_LARGE
    assert fit_status(Profile({"vllm": 4.0}), "ollama", hw).status == UNKNOWN_VRAM
    assert fit_status(Profile({"ollama": 1.0}), "ollama", WorkerHardware("w")).reason == NO_GPU_REASON


# --- check_allocation --------------------------------------------------

names = st.sampled_from(["a", "b", "c", "d", "e"])
valid_profile = st.builds(
    Profile,
    vram_gb=st.fixed_dictionaries({"ollama": gb, "vllm": gb}),
)
alloc_profiles = st.dictionaries(names, valid_profile | profiles, max_size=5)
items = st.lists(
    st.builds(AllocationItem, model=names, runtime=st.sampled_from(RUNTIMES)), max_size=6
)


@settings(max_examples=100, deadline=None)
@given(items=items, profs=alloc_profiles, hw=hardware, reserve_gb=reserve)
def test_check_allocation_per_runtime(items, profs, hw, reserve_gb):
    result = check_allocation(items, profs, hw, reserve_gb=reserve_gb)

    unique = {(i.model, i.runtime) for i in items}
    figures = {k: expected_figure(profs.get(k[0]), k[1]) for k in unique}
    all_known = all(v is not None for v in figures.values())
    ollama = [v for (m, r), v in figures.items() if r == "ollama" and v is not None]
    vllm_total = sum(v for (m, r), v in figures.items() if r != "ollama" and v is not None)
    largest = max(ollama, default=0.0)
    available = hw.usable_gb(reserve_gb)

    assert result.available_gb == available
    assert abs(result.required_gb - (vllm_total + largest)) < 1e-6
    assert set(result.unknown) == {m for (m, r), v in figures.items() if v is None}
    accepted = all_known and all(o <= available for o in ollama) and vllm_total + largest <= available
    assert result.fits == accepted


def test_check_allocation_examples():
    hw = WorkerHardware("w", (Gpu("g", 12.0, 12.0),))
    profs = {
        "a": Profile({"ollama": 7.0}),
        "b": Profile({"ollama": 7.0}),
        "v": Profile({"vllm": 5.0}),
    }
    # Two 7 GB Ollama models share the GPU one at a time.
    assert check_allocation([AllocationItem("a", "ollama"), AllocationItem("b", "ollama")], profs, hw).fits
    # vLLM 5 + largest Ollama 7 = 12 fits; adding another vLLM does not.
    assert check_allocation([AllocationItem("v", "vllm"), AllocationItem("a", "ollama")], profs, hw).fits
    assert not check_allocation(
        [AllocationItem("v", "vllm"), AllocationItem("a", "ollama"), AllocationItem("v", "vllm")],
        {**profs, "v": Profile({"vllm": 6.0})},
        hw,
    ).fits
    # Unknown model is refused.
    assert not check_allocation([AllocationItem("zz", "ollama")], profs, hw).fits
