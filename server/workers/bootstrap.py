"""Reference pin decision mirrored by the Windows and Linux bootstraps (10.3).

The bootstraps accept the TLS handshake only when some certificate of the
presented chain has the pinned SHA-256 fingerprint. This module is the
reference implementation the tests use to check both.
"""

from __future__ import annotations

import hashlib
import hmac
from typing import Iterable

_HEX = frozenset("0123456789abcdef")


def _normalize_pin(pin: str) -> str | None:
    """Lowercase hex without ':' separators, or None if not 64 hex chars."""
    if not isinstance(pin, str):
        return None
    value = pin.replace(":", "").strip().lower()
    if len(value) != 64 or not set(value) <= _HEX:
        return None
    return value


def chain_matches(chain: Iterable[bytes], pin: str) -> bool:
    """True exactly when some DER certificate in ``chain`` hashes to ``pin``.

    ``chain`` holds DER-encoded certificates; ``pin`` is a SHA-256
    fingerprint in hex (case-insensitive, optional ':' separators). A
    malformed pin never matches.
    """
    wanted = _normalize_pin(pin)
    if wanted is None:
        return False
    return any(
        hmac.compare_digest(hashlib.sha256(bytes(cert)).hexdigest(), wanted)
        for cert in chain
    )
