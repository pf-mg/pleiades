"""License boundary checks for the LiteLLM fork in gateway/.

Validates: Requirements 2.2, 2.4, 2.6, 2.9
"""
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
GATEWAY = ROOT / "gateway"
LITELLM = GATEWAY / "litellm"
ENTERPRISE = LITELLM / "enterprise"
NOTICE = ROOT / "NOTICE"
UPSTREAM = GATEWAY / "UPSTREAM.md"
# Merge commit that added gateway/ with the pristine upstream content.
IMPORT_COMMIT = "85deb7784c"

SPDX_RE = re.compile(r"SPDX-License-Identifier:\s*([A-Za-z0-9.\-+ ()]+?)\s*(?:\*/|-->|$)")
HEADER_LINES = 30
SKIP_DIRS = {"node_modules", ".next", "__pycache__", ".git"}


def _normalize(text: str) -> str:
    return text.replace("\\", "/")


def _is_mit(expr: str) -> bool:
    return expr.strip().upper() == "MIT"


def _scan_spdx() -> list[tuple[Path, str]]:
    """Return (file, license expression) for every non-MIT SPDX header outside enterprise/."""
    found = []
    for path in LITELLM.rglob("*.py"):
        rel_parts = path.relative_to(LITELLM).parts
        if rel_parts[0] == "enterprise" or SKIP_DIRS.intersection(rel_parts):
            continue
        try:
            with path.open(encoding="utf-8", errors="ignore") as handle:
                head = [next(handle, "") for _ in range(HEADER_LINES)]
        except OSError:
            continue
        for line in head:
            match = SPDX_RE.search(line)
            if match and not _is_mit(match.group(1)):
                found.append((path, match.group(1)))
                break
    return found


def test_enterprise_directory_has_no_files():
    files = [p for p in ENTERPRISE.rglob("*") if p.is_file()] if ENTERPRISE.exists() else []
    assert files == [], f"files found under gateway/litellm/enterprise/: {files[:5]}"


def test_enterprise_dependency_not_declared():
    pyproject = (GATEWAY / "pyproject.toml").read_text(encoding="utf-8")
    assert not re.search(r"^\s*\"?litellm-enterprise", pyproject, re.MULTILINE)


def test_non_mit_spdx_headers_are_listed_in_notice():
    notice = _normalize(NOTICE.read_text(encoding="utf-8"))
    found = _scan_spdx()
    assert found, "scan found no non-MIT SPDX header; the scan itself may be broken"
    missing = [
        _normalize(str(p.relative_to(ROOT))) for p, _ in found
        if _normalize(str(p.relative_to(ROOT))) not in notice
    ]
    assert missing == [], f"SPDX headers not credited in NOTICE: {missing}"


def test_notice_credits_litellm_and_berri_ai():
    notice = NOTICE.read_text(encoding="utf-8")
    assert "LiteLLM" in notice and "Berri AI" in notice and "MIT" in notice


def _changed_premium_user_files() -> set[str]:
    diff = subprocess.run(
        [
            "git", "diff", IMPORT_COMMIT, "HEAD", "-U0", "--no-color", "--",
            "gateway", ":!gateway/litellm/enterprise", ":!gateway/UPSTREAM.md",
        ],
        cwd=ROOT, capture_output=True, text=True, encoding="utf-8", errors="replace", check=True,
    ).stdout
    files, current = set(), None
    for line in diff.splitlines():
        if line.startswith("+++ b/"):
            current = line[6:]
        elif line.startswith("--- a/"):
            current = line[6:]
        elif line[:1] in "+-" and "premium_user" in line and current:
            files.add(current)
    return files


def test_premium_user_changes_are_recorded_in_upstream():
    if shutil.which("git") is None:
        pytest.skip("git not available")
    probe = subprocess.run(
        ["git", "cat-file", "-e", f"{IMPORT_COMMIT}^{{commit}}"], cwd=ROOT, capture_output=True
    )
    if probe.returncode != 0:
        pytest.skip("import commit not present in this clone")
    upstream = _normalize(UPSTREAM.read_text(encoding="utf-8"))
    unrecorded = sorted(
        f for f in _changed_premium_user_files()
        if f not in upstream and f.removeprefix("gateway/") not in upstream
    )
    assert unrecorded == [], f"premium_user lines changed without a record in UPSTREAM.md: {unrecorded}"


def test_spdx_regex_detects_apache_header():
    assert SPDX_RE.search("# SPDX-License-Identifier: Apache-2.0").group(1) == "Apache-2.0"
    assert _is_mit("MIT") and not _is_mit("Apache-2.0")
