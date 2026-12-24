"""Pure decisions of the one-time identity migration (Requirement 4).

The Migration_Tool (``scripts/migrate-identities.py``) reads the rows of each table and the Identity_Map, then
asks :func:`partition_rows` which rows get a User_Id and which are Unresolved_Rows. What happens to an
Unresolved_Row (moved to ``<table>_unresolved``, deleted and printed, worker revoked, code expired) is the
tool's job; this module touches no database.

A row is looked up by its e-mail, trimmed and lowercased (Requirement 4.3). Several e-mails may map to the same
User_Id, which is how an old e-mail of a user resolves to that user (Requirement 4.8). Rows with no owner at all
(a worker or registration code without ``owner_email``) need no User_Id and are not passed in.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Callable, Generic, Iterable, Mapping, TypeVar

from server.auth.custom_auth import canonical_user_id

R = TypeVar("R")


@dataclass(frozen=True)
class Partition(Generic[R]):
    """The rows that get a User_Id, as ``(row, user_id)`` in input order, and the Unresolved_Rows in input order."""

    resolved: tuple[tuple[R, str], ...]
    unresolved: tuple[R, ...]


def normalize_email(email: str) -> str:
    """The form an e-mail is compared in: surrounding spaces removed, lowercase."""
    return email.strip().lower()


def normalize_identity_map(raw: Mapping[str, str]) -> dict[str, str]:
    """The Identity_Map with normalized e-mail keys and canonical lowercase User_Ids.

    Raises ``ValueError`` for an empty e-mail, a value that is not a canonical UUID, or two keys that normalize to
    the same e-mail with different User_Ids. The message names the e-mail, never anything else from the file.
    """
    result: dict[str, str] = {}
    for key, value in raw.items():
        if not isinstance(key, str) or not normalize_email(key):
            raise ValueError("Identity_Map has an empty e-mail")
        email = normalize_email(key)
        user_id = canonical_user_id(value) if isinstance(value, str) else None
        if user_id is None:
            raise ValueError(f"Identity_Map entry for {email} is not a canonical UUID")
        if result.get(email, user_id) != user_id:
            raise ValueError(f"Identity_Map maps {email} to two different User_Ids")
        result[email] = user_id
    return result


def partition_rows(
    rows: Iterable[R], identity_map: Mapping[str, str], email_of: Callable[[R], str]
) -> Partition[R]:
    """Split ``rows`` by whether the normalized ``email_of(row)`` is a key of ``identity_map``.

    ``identity_map`` must come from :func:`normalize_identity_map`. Each row lands in exactly one of the two
    sets; the result depends only on the rows and the map, so a second run with the same map gives the same
    assignment (Requirement 4.11).
    """
    resolved: list[tuple[R, str]] = []
    unresolved: list[R] = []
    for row in rows:
        user_id = identity_map.get(normalize_email(email_of(row)))
        if user_id is None:
            unresolved.append(row)
        else:
            resolved.append((row, user_id))
    return Partition(tuple(resolved), tuple(unresolved))
