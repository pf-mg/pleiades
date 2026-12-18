"""Windows Worker_Bundle layout built from the python.org embeddable package.

The interpreter must stay the signed python.org build (Defender attack surface reduction rules block
an unsigned one on managed machines), so ``build_zip`` copies it unchanged, rewrites only the
``._pth`` search path, and never ships the unsigned console-script launchers of the dependencies.
"""
from __future__ import annotations

import importlib.util
import io
import zipfile
from pathlib import Path

import pytest

_SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "build-worker-bundle.py"
_spec = importlib.util.spec_from_file_location("build_worker_bundle", _SCRIPT)
bundle = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(bundle)

_EXE = b"MZ signed python.exe bytes"
_EXEW = b"MZ signed pythonw.exe bytes"
_ORIGINAL_PTH = b"python313.zip\r\n.\r\n\r\n# Uncomment to run site.main() automatically\r\n#import site\r\n"


def _embed(extra: dict[str, bytes] | None = None, *, pth: bool = True, windowless: bool = True) -> zipfile.ZipFile:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        zf.writestr("python.exe", _EXE)
        if windowless:
            zf.writestr("pythonw.exe", _EXEW)
        zf.writestr("python313.dll", b"dll")
        zf.writestr("python313.zip", b"stdlib")
        if pth:
            zf.writestr("python313._pth", _ORIGINAL_PTH)
        for name, data in (extra or {}).items():
            zf.writestr(name, data)
    return zipfile.ZipFile(io.BytesIO(buf.getvalue()))


def _additions(tmp_path: Path) -> list[tuple[str, Path]]:
    deps = tmp_path / "deps"
    (deps / "httpx").mkdir(parents=True)
    (deps / "httpx" / "__init__.py").write_bytes(b"x = 1\n")
    (deps / "bin").mkdir()
    (deps / "bin" / "httpx.exe").write_bytes(b"MZ unsigned launcher")
    return bundle._added_files(deps, bundle.PLATFORMS["windows-x64"]["site_packages"],
                               frozenset(bundle._SKIPPED_DEP_DIRS))


def _members(data: bytes) -> dict[str, bytes]:
    with zipfile.ZipFile(io.BytesIO(data)) as zf:
        return {name: zf.read(name) for name in zf.namelist()}


def test_windows_bundle_keeps_the_signed_interpreter_and_rewrites_the_search_path(tmp_path):
    members = _members(bundle.build_zip(_embed(), _additions(tmp_path)))

    assert all(name.startswith("python/") for name in members)
    assert members["python/python.exe"] == _EXE
    assert members["python/pleiades-worker.exe"] == _EXE
    # Windowless copy of the signed pythonw.exe, byte for byte, for the scheduled task.
    assert members["python/pythonw.exe"] == _EXEW
    assert members["python/pleiades-workerw.exe"] == _EXEW
    pth = members["python/python313._pth"].decode("ascii").splitlines()
    assert pth[:3] == ["python313.zip", ".", "Lib\\site-packages"]
    assert "import site" not in [line.strip() for line in pth]
    assert members["python/Lib/site-packages/httpx/__init__.py"] == b"x = 1\n"


def test_windows_bundle_leaves_out_dependency_launchers(tmp_path):
    members = _members(bundle.build_zip(_embed(), _additions(tmp_path)))

    assert not [name for name in members if "/bin/" in name]
    assert sorted(name for name in members if name.endswith(".exe")) == [
        "python/pleiades-worker.exe", "python/pleiades-workerw.exe", "python/python.exe", "python/pythonw.exe"]


def test_windows_bundle_is_reproducible(tmp_path):
    additions = _additions(tmp_path)
    assert bundle.build_zip(_embed(), additions) == bundle.build_zip(_embed(), additions)


def test_windows_bundle_refuses_an_archive_without_the_search_path_file(tmp_path):
    with pytest.raises(SystemExit, match="_pth"):
        bundle.build_zip(_embed(pth=False), _additions(tmp_path))


@pytest.mark.parametrize("name", ["sub/evil.dll", "..\\evil.dll", ".hidden"])
def test_windows_bundle_refuses_unexpected_members(tmp_path, name):
    with pytest.raises(SystemExit, match="unexpected member"):
        bundle.build_zip(_embed({name: b"x"}), _additions(tmp_path))


def test_windows_interpreter_is_the_python_org_embeddable_package():
    spec = bundle.PLATFORMS["windows-x64"]
    assert spec["url"].startswith("https://www.python.org/ftp/python/")
    assert spec["url"].endswith("-embed-amd64.zip")
    assert len(spec["sha256"]) == 64


def test_windows_bundle_refuses_an_archive_without_pythonw(tmp_path):
    with pytest.raises(SystemExit, match="pythonw.exe"):
        bundle.build_zip(_embed(windowless=False), _additions(tmp_path))
