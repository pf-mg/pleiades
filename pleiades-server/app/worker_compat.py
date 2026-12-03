"""Helpers for the node -> worker rename.

Request bodies may carry the new ``worker_*`` fields or the legacy ``node_*``
fields. Responses carry both during the Transition_Period.
"""

from typing import Any, Mapping


def _first_present(body: Mapping[str, Any], *keys: str) -> Any | None:
    """Return the first value among ``keys`` that is present and not None/empty."""
    for key in keys:
        value = body.get(key)
        if value is not None and value != "":
            return value
    return None


def resolve_worker_id(body: Mapping[str, Any]) -> str | None:
    """Resolve the worker id from a request body, preferring ``worker_id``."""
    return _first_present(body, "worker_id", "node_id")


def resolve_worker_name(body: Mapping[str, Any]) -> str | None:
    """Resolve the worker name from a request body, preferring ``worker_name``."""
    return _first_present(body, "worker_name", "node_name")


def dual_worker_fields(worker_id: str) -> dict[str, str]:
    """Return the new and the legacy id fields with the same value."""
    return {"worker_id": worker_id, "node_id": worker_id}
