"""The three-way join of the Models tab of the Worker_Detail (spec worker-model-push-and-panel, Requirement 17.3).

The installed models (the Installed_Inventory), the allocated models (active Allocations) and the models the worker
announces are three sets of model names. The join returns one row per distinct name, with a flag for each set that
holds the name. The same function exists on the Panel in ``workerModelsJoin.ts``; both answer the same rows.

Names are compared exactly as given. Each source already uses the name Ollama lists.
"""

from __future__ import annotations

from typing import Any, Iterable, Mapping, Optional

FIT_FIELDS = (
    "loaded",
    "max_concurrency",
    "fit_status",
    "fit_reason",
    "required_vram_gb",
    "usable_vram_gb",
    "gpu_residency",
    "fit_checked_at",
)


def _name(row: Mapping[str, Any]) -> str:
    return str(row["model"])


def _sort_key(name: str) -> tuple[str, str]:
    return (name.lower(), name)


def join_worker_models(
    installed: Iterable[Mapping[str, Any]],
    allocated: Iterable[Mapping[str, Any]],
    announced: Iterable[Mapping[str, Any]],
) -> list[dict[str, Any]]:
    """One row per distinct model name, in name order.

    ``installed`` rows carry ``model`` and ``size_bytes``. ``allocated`` rows carry ``model``. ``announced`` rows carry
    ``model``, ``runtime`` and the fit fields of ``FIT_FIELDS``. When a name is announced under several runtimes, the
    row takes the one whose runtime sorts first, so the answer does not depend on the input order.
    """
    installed_by_name: dict[str, Mapping[str, Any]] = {}
    for row in installed:
        installed_by_name.setdefault(_name(row), row)
    allocated_names = {_name(row) for row in allocated}
    announced_by_name: dict[str, Mapping[str, Any]] = {}
    for row in sorted(announced, key=lambda r: str(r.get("runtime") or "")):
        announced_by_name.setdefault(_name(row), row)

    names = sorted({*installed_by_name, *allocated_names, *announced_by_name}, key=_sort_key)
    rows: list[dict[str, Any]] = []
    for name in names:
        inst = installed_by_name.get(name)
        ann = announced_by_name.get(name)
        size: Optional[Any] = inst.get("size_bytes") if inst is not None else None
        row: dict[str, Any] = {
            "model": name,
            "installed": inst is not None,
            "allocated": name in allocated_names,
            "announced": ann is not None,
            "size_bytes": size,
            "runtime": ann.get("runtime") if ann is not None else None,
        }
        for field in FIT_FIELDS:
            row[field] = ann.get(field) if ann is not None else None
        rows.append(row)
    return rows


__all__ = ["FIT_FIELDS", "join_worker_models"]
