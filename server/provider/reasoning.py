"""Reasoning normalization for streamed deltas (pure, no I/O)."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any

# Order of precedence when a supplier sends more than one field.
REASONING_FIELDS: tuple[str, ...] = ("reasoning_content", "reasoning", "thinking")


def _text(value: Any) -> str:
    return value if isinstance(value, str) else ""


def normalize_delta(delta: Mapping[str, Any] | None) -> tuple[str, str]:
    """Return ``(content, reasoning)`` for one delta.

    Reasoning is read from ``reasoning_content``, ``reasoning`` or ``thinking``
    (first non-empty one wins). ``content`` is returned untouched and never
    receives reasoning text. Missing or non-string fields yield ``""``.
    """
    if not delta:
        return "", ""
    content = _text(delta.get("content"))
    reasoning = ""
    for field in REASONING_FIELDS:
        reasoning = _text(delta.get(field))
        if reasoning:
            break
    return content, reasoning


def normalized_delta_dict(delta: Mapping[str, Any] | None) -> dict[str, str]:
    """Build a delta dict that carries only non-empty ``content`` and
    ``reasoning_content`` (no empty reasoning field)."""
    content, reasoning = normalize_delta(delta)
    out: dict[str, str] = {}
    if content:
        out["content"] = content
    if reasoning:
        out["reasoning_content"] = reasoning
    return out
