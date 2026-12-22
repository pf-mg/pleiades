"""Alias_Key: an e-mail normalized for comparison only (Requirement 14.7).

Used only to annotate possible duplicate accounts in the Panel. Never use it for lookup or quota.
"""
from __future__ import annotations

_DOT_INSENSITIVE_DOMAINS = frozenset({"gmail.com", "googlemail.com"})


def alias_key(email: str) -> str:
    """Lowercase, drop the ``+tag`` of the local part and, for Gmail domains only, its dots."""
    value = email.strip().lower()
    local, sep, domain = value.rpartition("@")
    if not sep:
        return value
    local = local.split("+", 1)[0]
    if domain in _DOT_INSENSITIVE_DOMAINS:
        local = local.replace(".", "")
    return f"{local}@{domain}"
