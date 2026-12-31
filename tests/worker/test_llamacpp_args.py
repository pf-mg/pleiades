from worker.runtimes.llamacpp_args import (
    FORBIDDEN_OPTIONS,
    build_llama_server_args,
    redact_args,
    restart_delay,
    select_cuda_build,
)


def test_args_loopback_gpu_and_redaction():
    args = build_llama_server_args("m.gguf", 8123, "secret-key", 4096, 2)
    assert args[args.index("--host") + 1] == "127.0.0.1"
    assert args[args.index("--n-gpu-layers") + 1] == "999"
    assert not FORBIDDEN_OPTIONS & set(args)
    assert "secret-key" not in " ".join(redact_args(args))


def test_cuda_selection():
    assert select_cuda_build("581.15") == "cuda13"
    assert select_cuda_build("551.61") == "cuda12"
    assert select_cuda_build("470.1") is None
    assert select_cuda_build(None) is None


def test_backoff_monotonic_and_bounded():
    delays = [restart_delay(n, 1.0, 30.0) for n in range(0, 200)]
    assert delays == sorted(delays)
    assert max(delays) == 30.0
