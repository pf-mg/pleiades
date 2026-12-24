"""Alias_Key: an e-mail normalized for comparison only (Requirement 14.7).

Used only to annotate possible duplicate accounts in the Panel. Never use it for lookup or quota.
"""
from __future__ import annotations

from typing import Iterable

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


def duplicate_groups(rows: "Iterable[tuple[str, str]]") -> "dict[str, list[dict[str, str]]]":
    """For each ``user_id`` that shares its Alias_Key with other records, the other ``{user_id, email}`` entries.

    ``rows`` are ``(user_id, email)`` pairs. A user with no look-alike is absent from the result. The order of the
    others is by e-mail then user id, so the answer does not depend on the order of ``rows``.
    """
    groups: dict[str, list[tuple[str, str]]] = {}
    for user_id, email in rows:
        if email:
            groups.setdefault(alias_key(email), []).append((user_id, email))
    out: dict[str, list[dict[str, str]]] = {}
    for members in groups.values():
        if len(members) < 2:
            continue
        for user_id, _ in members:
            others = sorted((m for m in members if m[0] != user_id), key=lambda m: (m[1].lower(), m[0]))
            out[user_id] = [{"user_id": uid, "email": mail} for uid, mail in others]
    return out
