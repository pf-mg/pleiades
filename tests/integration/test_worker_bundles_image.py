"""Image smoke test: the `worker-bundles` stage of deploy/Dockerfile.gateway produces manifest.json plus the
windows-x64 zip and linux-x64 tar.gz, and every manifest sha256 and size match the files.

Builds only that stage (~90 s, downloads the pinned interpreters) and removes the image and container afterwards.
Skipped without docker.

"""

from __future__ import annotations

import importlib.util
import json
import shutil
import subprocess
import uuid
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parents[2]
DOCKERFILE = REPO_ROOT / "deploy" / "Dockerfile.gateway"

pytestmark = pytest.mark.skipif(shutil.which("docker") is None, reason="docker not available")


def _load_bundle_script():
    spec = importlib.util.spec_from_file_location("build_worker_bundle", REPO_ROOT / "scripts" / "build-worker-bundle.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _docker(*args: str, check: bool = True, timeout: int = 900) -> subprocess.CompletedProcess:
    return subprocess.run(["docker", *args], capture_output=True, text=True, check=check, timeout=timeout)


def test_worker_bundles_stage_contains_verified_bundles(tmp_path):
    if _docker("info", check=False, timeout=60).returncode != 0:
        pytest.skip("docker daemon not reachable")
    tag = f"pleiades-worker-bundles-smoke:{uuid.uuid4().hex[:12]}"
    container = ""
    out = tmp_path / "worker-bundles"
    try:
        build = _docker("buildx", "build", "--target", "worker-bundles", "--load", "-t", tag,
                        "-f", str(DOCKERFILE), str(REPO_ROOT), check=False)
        assert build.returncode == 0, build.stderr[-2000:]
        container = _docker("create", tag).stdout.strip()
        _docker("cp", f"{container}:/app/worker-bundles/.", str(out))
    finally:
        if container:
            _docker("rm", "-f", container, check=False)
        _docker("image", "rm", "-f", tag, check=False)

    manifest = json.loads((out / "manifest.json").read_text("utf-8"))
    files = {entry["file"] for entry in manifest["bundles"]}
    assert any(f.endswith("-windows-x64.zip") for f in files), files
    assert any(f.endswith("-linux-x64.tar.gz") for f in files), files
    assert {p.name for p in out.iterdir()} == files | {"manifest.json"}
    assert _load_bundle_script().verify_bundle_dir(out) == []
