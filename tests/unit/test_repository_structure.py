"""Repository structure checks.

The layout of the repository (folders, upstream record, removal of the v0
prototype) is checked against the tracked files, so a local build directory or a
stray local file does not change the outcome.

"""
from __future__ import annotations

import re
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def _tracked() -> list[str]:
    try:
        out = subprocess.run(
            ["git", "ls-files", "-z"], cwd=ROOT, capture_output=True, check=True, timeout=60
        ).stdout.decode("utf-8", errors="replace")
    except (OSError, subprocess.CalledProcessError):
        pytest.skip("git is not available")
    return [p for p in out.split("\0") if p]


def _top_level_dirs(files: list[str]) -> set[str]:
    return {f.split("/", 1)[0] for f in files if "/" in f}


def _subdirs(files: list[str], prefix: str) -> set[str]:
    return {f[len(prefix):].split("/", 1)[0] for f in files if f.startswith(prefix) and "/" in f[len(prefix):]}


def test_root_has_the_expected_folders_and_no_v0_folders():
    top = _top_level_dirs(_tracked())
    assert {"gateway", "server", "worker", "deploy", "docs", "scripts", "tests"} <= top
    for removed in ("pleiades-observatory", "pleiades-server", "pleiades-worker", "data"):
        assert removed not in top


def test_server_folders_are_direct_children_of_server():
    subdirs = _subdirs(_tracked(), "server/")
    assert {"auth", "provider", "scheduler", "quotas", "workers", "governance", "audit", "migrations"} <= subdirs
    assert "legacy" not in subdirs and "pleiades-server" not in subdirs


def test_worker_folders_are_direct_children_of_worker():
    subdirs = _subdirs(_tracked(), "worker/")
    assert {"cli", "runtimes", "install"} <= subdirs
    assert "pleiades-worker" not in subdirs


def test_gateway_keeps_the_upstream_license_and_has_no_enterprise_files():
    license_text = (ROOT / "gateway" / "LICENSE").read_text(encoding="utf-8", errors="replace")
    assert "Berri AI" in license_text and "MIT" in license_text.upper()
    enterprise = [f for f in _tracked() if f.startswith("gateway/litellm/enterprise/")]
    assert enterprise == []
    assert not (ROOT / "gateway" / "litellm" / "enterprise").exists()


def test_upstream_record_names_the_imported_version_and_commit():
    text = (ROOT / "gateway" / "UPSTREAM.md").read_text(encoding="utf-8")
    assert re.search(r"`v\d+\.\d+\.\d+`", text)
    assert re.search(r"`[0-9a-f]{40}`", text)
    assert "litellm/enterprise/" in text
    assert (ROOT / "scripts" / "update-gateway").is_file()


def test_v0_prototype_files_are_gone():
    files = _tracked()
    assert not [f for f in files if re.fullmatch(r"scripts/(start|test)-[^/]+\.sh", f)]
    assert not [f for f in files if f in ("docker-compose.yml", "scripts/stop.sh", "scripts/rotate-credentials.py")]
    assert not [f for f in files if f.startswith(("server/legacy/", "data/"))]
    # The old HTTP local_api prototype is gone; the current worker/cli/local_api.py
    # is a different module (named pipe / Unix socket), so it is not forbidden.
    for name in ("headless", "desktop_ui", "prompt_console"):
        assert f"worker/cli/{name}.py" not in files
    assert (ROOT / "deploy" / "docker-compose.yml").is_file()


def test_no_node_aliases_redis_or_admin_api_key_in_code_and_deploy_files():
    files = [
        f for f in _tracked()
        if f.startswith(("server/", "worker/", "deploy/", "scripts/")) and f != "scripts/scan-secrets.py"
        and f.endswith((".py", ".ps1", ".sh", ".yml", ".yaml", ".toml", ".txt", ".example", "Dockerfile"))
    ]
    banned = re.compile(r"PLEIADES_ADMIN_API_KEY|PLEIADES_NODE_TOKEN|node-config\.json|\bredis\b", re.IGNORECASE)
    hits = []
    for rel in files:
        text = (ROOT / rel).read_text(encoding="utf-8", errors="replace")
        for lineno, line in enumerate(text.splitlines(), start=1):
            if banned.search(line):
                hits.append(f"{rel}:{lineno}")
    assert hits == []
