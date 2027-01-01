"""Pure input size checks for External_Backend requests.

No I/O. A request is rejected before the supplier is called if and only if the
estimate exceeds the limit. A limit of ``None`` means no limit is configured.
"""
from __future__ import annotations

from dataclasses import dataclass


class InputTooLargeError(ValueError):
    """The request exceeds a size limit. Maps to HTTP 400."""

    status_code = 400

    def __init__(self, kind: str, estimate: int, limit: int) -> None:
        self.kind = kind
        self.estimate = estimate
        self.limit = limit
        super().__init__(f"{kind} {estimate} exceeds limit {limit}")


@dataclass(frozen=True)
class LimitCheck:
    ok: bool
    kind: str
    estimate: int
    limit: int | None


def exceeds(estimate: int | float, limit: int | float | None) -> bool:
    """True if and only if a limit is set and the estimate is above it."""
    return limit is not None and estimate > limit


def check_input_tokens(estimated_tokens: int, max_input_tokens: int | None) -> LimitCheck:
    return LimitCheck(
        not exceeds(estimated_tokens, max_input_tokens),
        "input_tokens",
        estimated_tokens,
        max_input_tokens,
    )


def check_audio_bytes(size_bytes: int, max_bytes: int | None) -> LimitCheck:
    return LimitCheck(not exceeds(size_bytes, max_bytes), "audio_bytes", size_bytes, max_bytes)


def enforce_input_tokens(estimated_tokens: int, max_input_tokens: int | None) -> None:
    """Raise InputTooLargeError when the estimate exceeds ``max_input_tokens``."""
    r = check_input_tokens(estimated_tokens, max_input_tokens)
    if not r.ok:
        raise InputTooLargeError(r.kind, r.estimate, int(r.limit))  # type: ignore[arg-type]


def enforce_audio_bytes(size_bytes: int, max_bytes: int | None) -> None:
    """Raise InputTooLargeError when the audio is larger than ``max_bytes``."""
    r = check_audio_bytes(size_bytes, max_bytes)
    if not r.ok:
        raise InputTooLargeError(r.kind, r.estimate, int(r.limit))  # type: ignore[arg-type]
