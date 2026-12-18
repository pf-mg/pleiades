"""Cloud models run on a remote service, so Pleiades never lists or serves them."""

from __future__ import annotations

from typing import Iterable

from server.workers.protocol import AnnouncedModel

CLOUD_SUFFIXES = (":cloud", "-cloud")


def is_cloud_model(name: str) -> bool:
    """True when the model name ends in ``:cloud`` or ``-cloud``."""
    return isinstance(name, str) and name.endswith(CLOUD_SUFFIXES)


def drop_cloud_models(models: Iterable[AnnouncedModel]) -> tuple[tuple[AnnouncedModel, ...], int]:
    """Return the models that are not cloud models and how many were dropped."""
    items = tuple(models)
    kept = tuple(m for m in items if not is_cloud_model(m.name))
    return kept, len(items) - len(kept)
