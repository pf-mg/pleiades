"""Every Error_Code of the Panel routes has a localized text in both Panel languages (spec worker-model-push-and-panel,
Requirement 25.11)."""

from __future__ import annotations

import importlib
import json
import re
from pathlib import Path

import pytest

from server.admin.error_codes import ERROR_CODES
from server.errors import ERROR_TABLE

LOCALES = Path(__file__).resolve().parents[2] / "gateway/litellm/ui/litellm-dashboard/src/i18n/locales"
EXTRA_CODES = ("worker_updating", "stalled", "timeout", "worker_lost", "unknown")


def _errors(language: str) -> dict[str, str]:
    return json.loads((LOCALES / f"{language}.json").read_text(encoding="utf-8"))["pleiades"]["errors"]


@pytest.mark.parametrize("language", ["en", "pt-BR"])
def test_every_error_code_has_a_panel_text(language: str) -> None:
    texts = _errors(language)
    missing = [code for code in (*ERROR_CODES, *EXTRA_CODES) if not str(texts.get(code, "")).strip()]
    assert missing == []


def test_both_languages_have_the_same_error_keys() -> None:
    assert sorted(_errors("en")) == sorted(_errors("pt-BR"))


# Modules that hold the routes of the spec, and the modules whose string constants are the codes those routes raise.
ROUTE_MODULES = (
    "server.admin.overview_routes",
    "server.admin.worker_detail",
    "server.workers.agent_update_routes",
    "server.workers.model_push_routes",
    "server.workers.pause_routes",
    "server.workers.worker_settings",
)
CODE_CONSTANT_MODULES = ("server.workers.pause", "server.workers.model_push", "server.workers.worker_settings")
RAISE_PATTERNS = (r'"code":\s*"([a-z_]+)"', r'_error\(\s*"([a-z_]+)"', r'RouteError\(\s*"([a-z_]+)"')


def test_every_code_the_new_routes_raise_is_in_the_tuple() -> None:
    raised: set[str] = set()
    for name in ROUTE_MODULES:
        source = Path(importlib.import_module(name).__file__).read_text(encoding="utf-8")
        for pattern in RAISE_PATTERNS:
            raised |= set(re.findall(pattern, source))
    for name in CODE_CONSTANT_MODULES:
        module = importlib.import_module(name)
        raised |= {v for k, v in vars(module).items() if k.isupper() and isinstance(v, str) and v in ERROR_TABLE}
    assert raised, "the scan found no code"
    # Operation results (stalled, timeout, worker_lost) are stored on an operation, not raised by a route, and EXTRA_CODES lists them.
    assert sorted(raised - set(ERROR_CODES) - set(EXTRA_CODES)) == []


def test_the_tuple_has_no_duplicate_and_every_code_has_a_status() -> None:
    assert len(ERROR_CODES) == len(set(ERROR_CODES))
    assert sorted(set(ERROR_CODES) - set(ERROR_TABLE)) == []
