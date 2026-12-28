"""The Curated_List: a short list of popular Ollama library models, read from a data file.

The list lives in ``server/workers/curated_models.json`` (or the file named by ``PLEIADES_CURATED_MODELS_FILE``),
not in code, so changing it needs no code release. It holds at most 50 entries, each of which matches the
Reference_Format. An invalid entry is ignored and only its position is logged (Requirement 9.5), never its
content. A missing or unreadable file gives an empty list and one warning.
"""

from __future__ import annotations

import json
import logging
import os
from pathlib import Path
from typing import Any, Mapping, Optional

from server.workers.model_push import parse_model_reference

logger = logging.getLogger(__name__)

MAX_CURATED_ENTRIES = 50
MAX_CURATED_FILE_BYTES = 256 * 1024
DEFAULT_CURATED_FILE = Path(__file__).resolve().with_name("curated_models.json")


def curated_path(env: Optional[Mapping[str, str]] = None) -> Path:
    env = os.environ if env is None else env
    configured = (env.get("PLEIADES_CURATED_MODELS_FILE") or "").strip()
    return Path(configured) if configured else DEFAULT_CURATED_FILE


def parse_curated_list(document: Any) -> list[str]:
    """Valid, distinct references of a parsed document ``{"models": [...]}`` (or a bare list), at most 50."""
    entries = document.get("models") if isinstance(document, dict) else document
    if not isinstance(entries, list):
        logger.warning("curated model list ignored: the document has no list of models")
        return []
    out: list[str] = []
    for position, entry in enumerate(entries):
        if parse_model_reference(entry) is None:
            logger.warning("curated model list: entry at position %d ignored (invalid reference)", position)
            continue
        if entry in out:
            continue
        if len(out) >= MAX_CURATED_ENTRIES:
            logger.warning("curated model list: entry at position %d ignored (more than %d entries)", position, MAX_CURATED_ENTRIES)
            continue
        out.append(entry)
    return out


def load_curated_list(path: Optional[Path] = None) -> list[str]:
    """Read the Curated_List file. Any read or parse failure gives an empty list."""
    target = path or curated_path()
    try:
        if target.stat().st_size > MAX_CURATED_FILE_BYTES:
            logger.warning("curated model list ignored: the file is larger than %d bytes", MAX_CURATED_FILE_BYTES)
            return []
        return parse_curated_list(json.loads(target.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        logger.warning("curated model list could not be read")
        return []
