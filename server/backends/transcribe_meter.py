"""Metering of transcriptions: audio seconds to Weighted_Tokens.

No I/O. Weighted_Tokens = seconds times ``PLEIADES_STT_TOKENS_PER_SECOND``. Admission has no duration yet, so it
estimates the seconds from the file size and ``PLEIADES_STT_MIN_BYTES_PER_SECOND`` (the lowest bitrate accepted, so
the estimate is an upper bound). Settlement uses the ``duration`` the speech backend returned.
"""
from __future__ import annotations

import math
import os
from collections.abc import Mapping

DEFAULT_TOKENS_PER_SECOND = 10.0
DEFAULT_MIN_BYTES_PER_SECOND = 4000
MAX_WEIGHTED_TOKENS = 2**63 - 1  # largest value a BIGINT counter holds


def _positive_float(value: str | None, default: float) -> float:
    try:
        parsed = float(value) if value not in (None, "") else default
    except ValueError:
        return default
    return parsed if math.isfinite(parsed) and parsed > 0 else default


def tokens_per_second(env: Mapping[str, str] | None = None) -> float:
    env = os.environ if env is None else env
    return _positive_float(env.get("PLEIADES_STT_TOKENS_PER_SECOND"), DEFAULT_TOKENS_PER_SECOND)


def min_bytes_per_second(env: Mapping[str, str] | None = None) -> float:
    env = os.environ if env is None else env
    return _positive_float(env.get("PLEIADES_STT_MIN_BYTES_PER_SECOND"), float(DEFAULT_MIN_BYTES_PER_SECOND))


def seconds_to_weighted_tokens(seconds: float, rate: float | None = None) -> int:
    """Weighted_Tokens of ``seconds`` of audio: not negative, monotonic, rounded up to a whole token."""
    if rate is None:
        rate = tokens_per_second()
    if not math.isfinite(seconds) or seconds <= 0 or rate <= 0:
        return 0
    product = seconds * rate
    if not math.isfinite(product):
        return MAX_WEIGHTED_TOKENS  # the product overflowed: a huge cap keeps the result finite and monotonic
    return min(math.ceil(product), MAX_WEIGHTED_TOKENS)


def estimate_seconds(size_bytes: int, bytes_per_second: float | None = None) -> float:
    """Upper bound of the duration of a file of ``size_bytes``, for admission."""
    if bytes_per_second is None:
        bytes_per_second = min_bytes_per_second()
    if size_bytes <= 0 or bytes_per_second <= 0:
        return 0.0
    return size_bytes / bytes_per_second


def estimate_weighted_tokens(size_bytes: int, env: Mapping[str, str] | None = None) -> int:
    """Weighted_Tokens reserved at admission for a file of ``size_bytes``."""
    return seconds_to_weighted_tokens(
        estimate_seconds(size_bytes, min_bytes_per_second(env)), tokens_per_second(env)
    )
