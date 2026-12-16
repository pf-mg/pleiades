"""VLLM never offloads to the CPU.

"""

from __future__ import annotations

import pytest
from hypothesis import given, settings, strategies as st

from worker.cli.allocation import (
    VLLM_ARGUMENTS,
    VLLM_FORBIDDEN_ARGUMENTS,
    AllocationRefusedError,
    vllm_flags,
)

SAFE_STR = st.from_regex(r"[A-Za-z0-9_.\-]{1,64}", fullmatch=True)
VALUES = {
    int: st.integers(min_value=1, max_value=10_000),
    float: st.floats(min_value=0.01, max_value=1e6, allow_nan=False, allow_infinity=False),
    str: SAFE_STR,
    bool: st.booleans(),
}


@st.composite
def accepted_arguments(draw):
    keys = draw(st.sets(st.sampled_from(sorted(VLLM_ARGUMENTS)), max_size=len(VLLM_ARGUMENTS)))
    return {key: draw(VALUES[VLLM_ARGUMENTS[key]]) for key in keys}


@settings(max_examples=100, deadline=None)
@given(accepted_arguments())
def test_flags_always_end_with_no_offload_and_contain_it_once(arguments):
    flags = vllm_flags(arguments)
    assert flags[-4:] == ["--cpu-offload-gb", "0", "--swap-space", "0"]
    assert flags.count("--cpu-offload-gb") == 1
    assert flags.count("--swap-space") == 1


@settings(max_examples=100, deadline=None)
@given(
    accepted_arguments(),
    st.sets(st.sampled_from(sorted(VLLM_FORBIDDEN_ARGUMENTS)), min_size=1),
    st.one_of(st.integers(min_value=0, max_value=64), st.text(max_size=5)),
)
def test_offload_arguments_are_refused(arguments, forbidden, value):
    with pytest.raises(AllocationRefusedError):
        vllm_flags({**arguments, **{key: value for key in forbidden}})
