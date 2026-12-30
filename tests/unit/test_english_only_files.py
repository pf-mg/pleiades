"""The files that spec worker-model-push-and-panel adds hold no letter outside English (Requirement 25.10).

User-facing Portuguese, Spanish and Chinese live only in the Panel Locale_Files and in ``docs/pt-BR``; neither is scanned here.
The Panel offers four languages (spec language-theme-standardization), which supersedes the English and Portuguese only rule. The
institutional-term scan of the same files is ``scripts/scan-neutrality.py``, run over the whole tree by ``pnpm check:neutrality``.
"""
from __future__ import annotations

import unicodedata
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
PANEL = "gateway/litellm/ui/litellm-dashboard/src"

GLOBS = (
    "server/admin/error_codes.py",
    "server/admin/overview*.py",
    "server/admin/worker_detail.py",
    "server/admin/worker_rows.py",
    "server/admin/worker_models_join.py",
    "server/workers/agent_update*.py",
    "server/workers/curated_models.*",
    "server/workers/model_operations.py",
    "server/workers/model_push*.py",
    "server/workers/model_registry.py",
    "server/workers/pause*.py",
    "server/workers/worker_settings.py",
    "server/migrations/versions/0014_*.py",
    "server/migrations/versions/0015_*.py",
    "server/migrations/versions/0016_*.py",
    "worker/cli/auto_update.py",
    "worker/cli/model_push.py",
    "worker/cli/pause.py",
    "worker/cli/swap/*",
    "worker/cli/commands.py",
    "worker/install/pleiades-worker-start.ps1",
    "tests/unit/test_model_push*.py",
    "tests/unit/test_pause_*.py",
    "tests/unit/test_agent_update.py",
    "tests/unit/test_admin_overview_routes.py",
    "tests/unit/test_panel_error_keys.py",
    "tests/unit/test_worker_detail_and_settings.py",
    "tests/unit/test_english_only_files.py",
    "tests/property/test_agent_update_property.py",
    "tests/property/test_model_push_property.py",
    "tests/property/test_overview_property.py",
    "tests/property/test_pause_property.py",
    "tests/property/test_worker_panel_property.py",
    "tests/worker/test_auto_update.py",
    "tests/worker/test_cli_pause.py",
    "tests/worker/test_use_scope.py",
    "tests/worker/test_worker_model_push.py",
    f"{PANEL}/components/pleiades/*.ts",
    f"{PANEL}/components/pleiades/*.tsx",
    f"{PANEL}/lib/pleiades/*.ts",
    "docs/architecture.md",
    "docs/fork-vs-upstream.md",
    "docs/operations.md",
)


# Screens of the quota spec (quota-identity-hardening) that share the directory; they are not files of this spec.
OTHER_SPEC_PREFIXES = ("Quota", "UserDetail", "quotas", "Access", "Audit", "Auto")


NATIVE_NAMES = {"Português (Brasil)": "Portuguese", "Português": "Portuguese", "Español": "Spanish", "中文 (简体)": "Chinese"}


def _files() -> list[Path]:
    found: set[Path] = set()
    for pattern in GLOBS:
        found |= {path for path in ROOT.glob(pattern) if path.is_file() and not path.name.startswith(OTHER_SPEC_PREFIXES)}
    return sorted(found)


def _foreign_letters(text: str) -> list[str]:
    return sorted({char for char in text if ord(char) > 127 and unicodedata.category(char).startswith("L")})


def test_the_scan_finds_the_new_files() -> None:
    names = {path.name for path in _files()}
    assert {"error_codes.py", "pause.py", "PauseIndicator.tsx", "operations.md"} <= names


@pytest.mark.parametrize("path", _files(), ids=lambda path: path.relative_to(ROOT).as_posix())
def test_no_letter_outside_english(path: Path) -> None:
    # The native names label the language links and the selector; they name the languages.
    text = path.read_text(encoding="utf-8")
    for native, english in NATIVE_NAMES.items():
        text = text.replace(native, english)
    assert _foreign_letters(text) == []
