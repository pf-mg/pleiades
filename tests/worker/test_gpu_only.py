"""GPU-only rules: no_gpu, offloaded and Llama_Server arguments (Requirements 4.1 to 4.4)."""
import pytest
from hypothesis import given, strategies as st

from cli.gpu_only import (
    assert_gpu_only_args,
    fits_fully_in_vram,
    loaded_model_action,
    served_models,
    serving_decision,
)
from runtimes.llamacpp_args import build_llama_server_args


def test_no_gpu_serves_nothing():
    decision = serving_decision(False)
    assert not decision.serve and decision.reason == "no_gpu"
    assert served_models(["a", "b"], False) == []
    assert served_models(["a", "b"], True) == ["a", "b"]


def test_offloaded_model_is_unloaded_and_reported():
    action = loaded_model_action(True, 10.0, 6.0)
    assert action.unload and action.unavailable_reason == "offloaded"


def test_resident_model_stays():
    action = loaded_model_action(True, 10.0, 10.0)
    assert not action.unload and action.unavailable_reason is None


@given(st.floats(1, 1e6), st.floats(0, 1e6))
def test_offloaded_iff_not_fully_in_vram(size, size_vram):
    action = loaded_model_action(True, size, size_vram)
    assert (action.unavailable_reason == "offloaded") == (not fits_fully_in_vram(size, size_vram))


def test_built_args_are_gpu_only():
    assert_gpu_only_args(build_llama_server_args("m.gguf", 8080, "k", 4096))


@pytest.mark.parametrize(
    "args",
    [
        ["--model", "m"],
        ["--n-gpu-layers", "10"],
        ["--n-gpu-layers", "auto"],
        ["--n-gpu-layers", "999", "--cpu-moe"],
        ["--n-gpu-layers=999", "--no-gpu"],
    ],
)
def test_cpu_fallback_args_rejected(args):
    with pytest.raises(ValueError):
        assert_gpu_only_args(args)
