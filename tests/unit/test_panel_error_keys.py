"""Every Error_Code of the Panel routes has a localized text in both Panel languages (spec worker-model-push-and-panel,
Requirement 25.11)."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from server.admin.error_codes import ERROR_CODES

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
