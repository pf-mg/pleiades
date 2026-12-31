"""Llama_Server arguments bind to loopback, put all layers on the GPU and never log the API key.

Feature: distributed-inference-workers, Property 16: Llama_Server arguments
**Validates: Requirements 2.2, 4.4**
"""
from __future__ import annotations

import pytest
from hypothesis import given, settings, strategies as st

from worker.cli.gpu_only import assert_gpu_only_args
from worker.runtimes.llamacpp_args import (
    FORBIDDEN_OPTIONS,
    LOOPBACK_HOST,
    REDACTED,
    build_llama_server_args,
    redact_args,
)

_path = st.text(alphabet="abcdefghijklmnop/._-0123456789", min_size=1, max_size=40).map(lambda s: "/models/" + s)
# Upper-case key never collides with the lower-case paths or numeric options.
_key = st.text(alphabet="ABCDEFGHJKLMNPQRSTUVWXYZ", min_size=12, max_size=40).map(lambda s: "KEY" + s)
_port = st.integers(min_value=1, max_value=65535)
_ctx = st.integers(min_value=1, max_value=1_000_000)
_parallel = st.integers(min_value=1, max_value=64)


def _value(args: list[str], option: str) -> str:
    return args[args.index(option) + 1]


@settings(max_examples=100, deadline=None)
@given(path=_path, port=_port, key=_key, ctx=_ctx, parallel=_parallel)
def test_llama_server_args_are_loopback_gpu_only_and_redacted(path, port, key, ctx, parallel):
    args = build_llama_server_args(path, port, key, ctx, parallel)

    assert _value(args, "--host") == LOOPBACK_HOST
    assert _value(args, "--port") == str(port)
    assert int(_value(args, "--n-gpu-layers")) >= 999
    assert not any(item.split("=", 1)[0] in FORBIDDEN_OPTIONS for item in args)
    assert_gpu_only_args(args)

    logged = redact_args(args)
    assert len(logged) == len(args)
    assert key not in logged
    assert key not in " ".join(logged)
    assert _value(logged, "--api-key") == REDACTED
    # Only the key value changes.
    assert [a for a, b in zip(args, logged) if a != b] == [key]


@pytest.mark.parametrize("option", sorted(FORBIDDEN_OPTIONS))
def test_gpu_only_check_rejects_forbidden_options(option):
    args = build_llama_server_args("/models/m.gguf", 8080, "KEYABCDEFGHIJKL", 4096)
    with pytest.raises(ValueError):
        assert_gpu_only_args([*args, option])


def test_gpu_only_check_rejects_missing_layers():
    with pytest.raises(ValueError):
        assert_gpu_only_args(["--host", LOOPBACK_HOST])
