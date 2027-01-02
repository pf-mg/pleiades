"""Pure helpers for the managed Llama_Server: arguments, CUDA build, back-off."""

from __future__ import annotations

import math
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


# Server defaults a model profile may set (task 16.3): name -> (kind, ...) and the flag it becomes. The Gateway checks the
# same list (``server/governance/llamacpp_options.py``); the Worker checks it again because it never trusts a message.
# ``ctx_size`` is not a flag: it caps the context the Worker plans, the plan sets ``--ctx-size``.
OPTION_SPECS: dict[str, tuple] = {
    "ctx_size": ("int", 512, 1_048_576),
    "reasoning_format": ("enum", ("deepseek", "none", "auto")),
    "jinja": ("bool",),
    "flash_attn": ("enum", ("on", "off", "auto")),
    "temp": ("float", 0.0, 5.0),
    "top_p": ("float", 0.0, 1.0),
    "top_k": ("int", 0, 1000),
    "min_p": ("float", 0.0, 1.0),
    "presence_penalty": ("float", -2.0, 2.0),
    "repeat_penalty": ("float", 0.0, 3.0),
    "cache_type_k": ("enum", ("f16", "q8_0", "q4_0")),
    "cache_type_v": ("enum", ("f16", "q8_0", "q4_0")),
}
_OPTION_FLAGS = {
    "reasoning_format": "--reasoning-format", "flash_attn": "--flash-attn", "temp": "--temp", "top_p": "--top-p",
    "top_k": "--top-k", "min_p": "--min-p", "presence_penalty": "--presence-penalty", "repeat_penalty": "--repeat-penalty",
    "cache_type_k": "--cache-type-k", "cache_type_v": "--cache-type-v",
}


class InvalidOptions(ValueError):
    """An option is not on the allow-list or is out of range (error code ``llamacpp_options_invalid``)."""

    code = "llamacpp_options_invalid"


def clean_options(raw: object) -> dict[str, object]:
    """The options with checked types and ranges. Raises ``InvalidOptions`` for an unknown key or a bad value."""
    if raw is None:
        return {}
    if not isinstance(raw, dict):
        raise InvalidOptions("options must be an object")
    clean: dict[str, object] = {}
    for key, value in raw.items():
        spec = OPTION_SPECS.get(key) if isinstance(key, str) else None
        if spec is None:
            raise InvalidOptions("unknown option")
        kind = spec[0]
        if kind == "bool":
            if not isinstance(value, bool):
                raise InvalidOptions(f"{key} must be true or false")
            clean[key] = value
        elif kind == "enum":
            if not isinstance(value, str) or value not in spec[1]:
                raise InvalidOptions(f"{key} is not an allowed value")
            clean[key] = value
        else:
            number = isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)
            if not number or (kind == "int" and isinstance(value, float) and not value.is_integer()):
                raise InvalidOptions(f"{key} must be a number")
            if not spec[1] <= value <= spec[2]:
                raise InvalidOptions(f"{key} is out of range")
            clean[key] = int(value) if kind == "int" else float(value)
    return clean


def option_args(options: object) -> list[str]:
    """The Llama_Server flags of the allow-listed ``options``. Nothing else can become an argument."""
    clean = clean_options(options)
    args: list[str] = []
    for key, value in clean.items():
        if key == "ctx_size":
            continue  # a cap on the planned context, not a flag
        if key == "jinja":
            args.append("--jinja" if value else "--no-jinja")
        else:
            args += [_OPTION_FLAGS[key], str(value)]
    return args


def context_cap(options: object) -> int | None:
    """The ``ctx_size`` option: the most context the profile wants, or ``None``."""
    value = clean_options(options).get("ctx_size")
    return int(value) if isinstance(value, int) else None


def build_llama_server_args(
    model_path: str,
    port: int,
    api_key: str,
    ctx_size: int,
    parallel: int = 1,
    options: object = None,
) -> list[str]:
    """Return the Llama_Server arguments (without the executable)."""
    if not (1 <= port <= 65535):
        raise ValueError("port out of range")
    if ctx_size < 1 or parallel < 1:
        raise ValueError("ctx_size and parallel must be positive")
    if not api_key:
        raise ValueError("api_key is required")
    extra = option_args(options)
    return [
        "--model", model_path,
        "--host", LOOPBACK_HOST,
        "--port", str(port),
        "--api-key", api_key,
        "--ctx-size", str(ctx_size),
        "--parallel", str(parallel),
        "--n-gpu-layers", "999",
        "--no-mmap",
        *extra,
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
