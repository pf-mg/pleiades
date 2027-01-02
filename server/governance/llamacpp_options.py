"""llama.cpp build and server defaults of a model profile (spec distributed-inference-workers, task 16.3).

A model profile may name a llama.cpp build (a variant of the Worker pin file ``worker/runtimes/llamacpp_pin.json``, or
nothing for the official build) and a small allow-list of server defaults. The Worker turns the defaults into
``llama-server`` flags; a free-form argument is never accepted, so a profile cannot add a CPU placement flag, a network
address or a file path.

The allow-list is repeated in ``worker/runtimes/llamacpp_args.py`` (the Worker checks it again, because the Worker never
trusts a message). ``tests/unit/test_llamacpp_options.py`` keeps the two lists equal.
"""

from __future__ import annotations

import json
import math
import re
from functools import lru_cache
from pathlib import Path
from typing import Any, Mapping, Optional

_DEFAULT_PIN = Path(__file__).resolve().parents[2] / "worker" / "runtimes" / "llamacpp_pin.json"
_NAME_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")

# name -> ("int" | "float", minimum, maximum) or ("enum", allowed values) or ("bool",)
OPTION_SPECS: Mapping[str, tuple[Any, ...]] = {
    "ctx_size": ("int", 512, 1_048_576),  # a cap on the context the Worker plans; never a fixed value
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


class InvalidLlamacppSettings(ValueError):
    """A build name or an option is outside what the Gateway accepts."""


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def validate_options(raw: Any) -> dict[str, Any]:
    """The options with checked types and ranges. Raises ``InvalidLlamacppSettings`` for an unknown key or a bad value."""
    if raw is None:
        return {}
    if not isinstance(raw, Mapping):
        raise InvalidLlamacppSettings("llamacpp_options must be an object")
    clean: dict[str, Any] = {}
    for key, value in raw.items():
        spec = OPTION_SPECS.get(key) if isinstance(key, str) else None
        if spec is None:
            raise InvalidLlamacppSettings(f"llamacpp_options: unknown option {str(key)[:40]!r}")
        kind = spec[0]
        if kind == "bool":
            if not isinstance(value, bool):
                raise InvalidLlamacppSettings(f"llamacpp_options.{key} must be true or false")
            clean[key] = value
        elif kind == "enum":
            if not isinstance(value, str) or value not in spec[1]:
                raise InvalidLlamacppSettings(f"llamacpp_options.{key} must be one of {', '.join(spec[1])}")
            clean[key] = value
        else:
            low, high = spec[1], spec[2]
            if not _is_number(value) or (kind == "int" and (isinstance(value, float) and not value.is_integer())):
                raise InvalidLlamacppSettings(f"llamacpp_options.{key} must be a number")
            if not low <= value <= high:
                raise InvalidLlamacppSettings(f"llamacpp_options.{key} must be between {low} and {high}")
            clean[key] = int(value) if kind == "int" else float(value)
    return clean


def pin_path() -> Path:
    return _DEFAULT_PIN


@lru_cache(maxsize=4)
def _variants(path: str) -> frozenset[str]:
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return frozenset()
    variants = data.get("variants") if isinstance(data, dict) else None
    return frozenset(k for k in variants if isinstance(k, str)) if isinstance(variants, dict) else frozenset()


def known_builds() -> list[str]:
    """The variant names of the Worker pin file this Gateway ships."""
    return sorted(_variants(str(pin_path())))


def validate_build(raw: Any) -> Optional[str]:
    """``None`` (the official build) or a variant name of the pin file. Raises ``InvalidLlamacppSettings`` otherwise."""
    if raw is None:
        return None
    if not isinstance(raw, str):
        raise InvalidLlamacppSettings("llamacpp_build must be a text or null")
    name = raw.strip()
    if not name:
        return None
    if not _NAME_RE.match(name) or name not in _variants(str(pin_path())):
        raise InvalidLlamacppSettings("llamacpp_build is not a build of the Worker pin file")
    return name


def wire_settings(build: Optional[str], options: Optional[Mapping[str, Any]]) -> dict[str, Any]:
    """The fields of the ``model_push`` and ``allocation`` messages: only what the profile sets."""
    fields: dict[str, Any] = {}
    if build:
        fields["llamacpp_build"] = build
    if options:
        fields["llamacpp_options"] = dict(options)
    return fields
