"""Pure helpers for the managed Llama_Server: arguments, CUDA build, back-off."""

from __future__ import annotations

import re

LOOPBACK_HOST = "127.0.0.1"
REDACTED = "***"

# Minimum NVIDIA driver (major) for each CUDA build of llama.cpp.
CUDA_BUILD_MIN_DRIVER: tuple[tuple[str, int], ...] = (
    ("cuda13", 580),
    ("cuda12", 525),
)

# Options that would place weights or experts on the CPU.
FORBIDDEN_OPTIONS = frozenset(
    {"--cpu-moe", "--n-cpu-moe", "--no-gpu", "--cpu-offload", "--mlock-cpu"}
)


def build_llama_server_args(
    model_path: str,
    port: int,
    api_key: str,
    ctx_size: int,
    parallel: int = 1,
) -> list[str]:
    """Return the Llama_Server arguments (without the executable)."""
    if not (1 <= port <= 65535):
        raise ValueError("port out of range")
    if ctx_size < 1 or parallel < 1:
        raise ValueError("ctx_size and parallel must be positive")
    if not api_key:
        raise ValueError("api_key is required")
    return [
        "--model", model_path,
        "--host", LOOPBACK_HOST,
        "--port", str(port),
        "--api-key", api_key,
        "--ctx-size", str(ctx_size),
        "--parallel", str(parallel),
        "--n-gpu-layers", "999",
        "--no-mmap",
    ]


def redact_args(args: list[str]) -> list[str]:
    """Return a copy of the arguments that is safe to log (API key hidden)."""
    out: list[str] = []
    hide_next = False
    for item in args:
        if hide_next:
            out.append(REDACTED)
            hide_next = False
            continue
        if item == "--api-key":
            hide_next = True
        out.append(item)
    return out


def parse_driver_major(driver_version: str | None) -> int | None:
    """Extract the major number from a driver string such as ``551.61``."""
    if not driver_version:
        return None
    match = re.match(r"\s*(\d+)", driver_version)
    return int(match.group(1)) if match else None


def select_cuda_build(driver_version: str | None) -> str | None:
    """Return ``cuda13`` or ``cuda12`` for the driver, or None if too old."""
    major = parse_driver_major(driver_version)
    if major is None:
        return None
    for build, minimum in CUDA_BUILD_MIN_DRIVER:
        if major >= minimum:
            return build
    return None


def restart_delay(failures: int, base: float = 1.0, maximum: float = 60.0) -> float:
    """Back-off delay in seconds after ``failures`` consecutive failures.

    Non-decreasing in ``failures`` and never above ``maximum``.
    """
    if base <= 0 or maximum <= 0:
        raise ValueError("base and maximum must be positive")
    if failures <= 0:
        return 0.0
    exponent = min(failures - 1, 62)
    return min(maximum, base * (2.0**exponent))
