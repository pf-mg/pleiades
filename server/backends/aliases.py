"""Pure alias filter and reconciliation for External_Backend model lists.

No I/O. The deny set is a setting (``PLEIADES_BACKEND_ALIAS_DENY``), never a
list of model names read from source. Entries use shell-style wildcards.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from fnmatch import fnmatchcase
from typing import Any

# Generic and market aliases (requirement 14.5). Overridable by the setting.
DEFAULT_ALIAS_DENY: tuple[str, ...] = (
    "default",
    "llm",
    "ocr",
    "stt",
    "chatgpt",
    "gpt-*",
    "whisper-1",
    "gpt-4-vision-preview",
)


def parse_deny_set(raw: str | Iterable[str] | None) -> tuple[str, ...]:
    """Parse the setting value (comma separated) into normalized patterns.

    ``None`` selects the default set; an empty string means an empty deny set.
    """
    if raw is None:
        return DEFAULT_ALIAS_DENY
    items = raw.split(",") if isinstance(raw, str) else list(raw)
    return tuple(p.strip().lower() for p in items if p and p.strip())


def is_denied(model_id: str, deny: Iterable[str]) -> bool:
    name = model_id.strip().lower()
    return any(fnmatchcase(name, str(p).strip().lower()) for p in deny)


def _entry_id(entry: Any) -> str | None:
    if isinstance(entry, str):
        return entry or None
    if isinstance(entry, Mapping):
        value = entry.get("id")
        if isinstance(value, str) and value:
            return value
    return None


def _entry_root(entry: Any, model_id: str) -> str:
    if isinstance(entry, Mapping):
        root = entry.get("root")
        if isinstance(root, str) and root.strip():
            return root.strip()
    return model_id


def filter_published(
    entries: Iterable[Any], deny: Iterable[str] = DEFAULT_ALIAS_DENY
) -> list[str]:
    """Return the ids to publish, in listed order.

    Denied ids are dropped. Among remaining ids sharing one ``root`` the first
    listed wins; the others are aliases. An id without ``root`` is its own root.
    """
    deny = tuple(deny)
    seen_roots: set[str] = set()
    seen_ids: set[str] = set()
    out: list[str] = []
    for entry in entries:
        model_id = _entry_id(entry)
        if model_id is None or model_id in seen_ids or is_denied(model_id, deny):
            continue
        seen_ids.add(model_id)
        root = _entry_root(entry, model_id)
        if root in seen_roots:
            continue
        seen_roots.add(root)
        out.append(model_id)
    return out


@dataclass(frozen=True)
class Reconciliation:
    added: tuple[str, ...]
    removed: tuple[str, ...]
    kept: tuple[str, ...]


def reconcile(
    known: Iterable[str],
    entries: Iterable[Any],
    deny: Iterable[str] = DEFAULT_ALIAS_DENY,
) -> Reconciliation:
    """Compare known published names with a fresh ``/models`` listing.

    ``added`` are new names (to register as ``pending_approval``), ``removed``
    are known names no longer published. Idempotent for an unchanged list.
    """
    wanted = filter_published(entries, deny)
    known_set = set(known)
    wanted_set = set(wanted)
    return Reconciliation(
        added=tuple(n for n in wanted if n not in known_set),
        removed=tuple(sorted(known_set - wanted_set)),
        kept=tuple(n for n in wanted if n in known_set),
    )
