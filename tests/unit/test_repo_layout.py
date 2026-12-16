"""Layout of the working tree on disk.

`test_repository_structure.py` checks the tracked files. This file checks the folders
that exist on disk, including the absence of the old v0 folders.

"""
from __future__ import annotations

from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


@pytest.mark.parametrize("name", ["gateway", "server", "worker", "deploy", "docs", "scripts", "tests"])
def test_root_folder_exists(name):
    assert (ROOT / name).is_dir()


@pytest.mark.parametrize(
    "name", ["auth", "provider", "scheduler", "quotas", "workers", "governance", "audit", "migrations"]
)
def test_server_folder_is_direct_child(name):
    assert (ROOT / "server" / name).is_dir()


@pytest.mark.parametrize("name", ["cli", "runtimes", "install"])
def test_worker_folder_is_direct_child(name):
    assert (ROOT / "worker" / name).is_dir()


@pytest.mark.parametrize("name", ["pleiades-observatory", "pleiades-server", "pleiades-worker", "data"])
def test_old_folders_are_gone(name):
    assert not (ROOT / name).exists()
    assert not (ROOT / "server" / name).exists()
    assert not (ROOT / "worker" / name).exists()
