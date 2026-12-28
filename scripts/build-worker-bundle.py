#!/usr/bin/env python3
"""Build the Worker_Bundles.

One self-contained archive per platform:

* ``pleiades-worker-<version>-windows-x64.zip``
* ``pleiades-worker-<version>-linux-x64.tar.gz``
* ``manifest.json`` with ``version`` and, per file, ``file``, ``sha256`` and ``size``.

Archive layout (everything under ``python/``):

* the CPython interpreter, unchanged:
  - Windows: the official python.org "embeddable package". Its ``python.exe`` and
    DLLs carry the Python Software Foundation Authenticode signature, which
    Microsoft Defender attack surface reduction rules (for example "Use advanced
    protection against ransomware") accept; an unsigned interpreter is blocked
    on managed machines;
  - Linux: the relocatable python-build-standalone ``install_only`` archive;
* the worker dependencies (``worker/requirements.txt``) in its ``site-packages``,
  installed with ``uv pip install --target --python-platform`` (console-script
  launchers under ``bin/`` are left out: the worker never runs them);
* ``worker/cli`` and ``worker/runtimes`` next to them, importable as the
  top-level packages ``cli`` and ``runtimes``;
* Windows only: ``python/python313._pth`` rewritten to add ``Lib\\site-packages``
  (``import site`` stays off, so the user site-packages and ``PYTHONPATH`` are
  never read), and ``python/pleiades-worker.exe``, a byte-for-byte copy of the
  signed ``python.exe`` (the signature does not cover the file name), so the
  process keeps the name ``pleiades-worker.exe``. Run it as
  ``pleiades-worker.exe -m cli <command>``. ``python/pleiades-workerw.exe`` is the same
  kind of copy of the signed ``pythonw.exe`` (GUI subsystem, no console window); the
  scheduled task runs it and the agent logs to a file.

The archives are built without extracting the interpreter to disk (Linux
symlinks do not survive on Windows), are sorted and carry fixed timestamps for
added files, so the same inputs give the same bytes.

Usage:
    python scripts/build-worker-bundle.py                       # both platforms
    python scripts/build-worker-bundle.py --platform windows-x64
    python scripts/build-worker-bundle.py --out dist/worker-bundles

``build_manifest`` and ``verify_bundle`` are pure and importable for tests.
"""
from __future__ import annotations

import argparse
import gzip
import hashlib
import io
import json
import re
import shutil
import subprocess
import sys
import tarfile
import tempfile
import urllib.request
import zipfile
from pathlib import Path
from typing import Callable, Mapping

REPO_ROOT = Path(__file__).resolve().parent.parent
WORKER_DIR = REPO_ROOT / "worker"
DEFAULT_OUT = REPO_ROOT / "dist" / "worker-bundles"  # `dist/` is gitignored

PYTHON_VERSION = "3.13"
PBS_RELEASE = "20261211"
PBS_CPYTHON = "3.13.18"
_PBS_BASE = f"https://github.com/astral-sh/python-build-standalone/releases/download/{PBS_RELEASE}"
# Latest 3.13 release with Windows binaries (3.13.18 is a source-only security release).
EMBED_CPYTHON = "3.13.17"

# Pinned interpreter archives. Update URL and hash together.
# * windows-x64: python.org embeddable package; SHA-256 from the python.org downloads API
#   (sha256_sum of the release file). python.exe, pythonw.exe and python313.dll are signed
#   by the Python Software Foundation.
# * linux-x64: python-build-standalone `install_only`; SHA-256 checked against the release's
#   SHA256SUMS file and the GitHub asset digest (release 20261211).
PLATFORMS: dict[str, dict[str, str]] = {
    "windows-x64": {
        "url": f"https://www.python.org/ftp/python/{EMBED_CPYTHON}/python-{EMBED_CPYTHON}-embed-amd64.zip",
        "sha256": "9e35319bffedab8b36ad44d8f377cb4f1733bcec257a0b6d04d94f01486ddb38",
        "cache_name": f"python-{EMBED_CPYTHON}-embed-amd64.zip",
        "uv_platform": "windows",
        "site_packages": "python/Lib/site-packages",
        "extension": "zip",
    },
    "linux-x64": {
        "url": f"{_PBS_BASE}/cpython-{PBS_CPYTHON}%2B{PBS_RELEASE}-x86_64-unknown-linux-gnu-install_only.tar.gz",
        "sha256": "edb354775570823a7f1e9beb417e53fa74463e194540178808eb6392bce02277",
        "cache_name": f"cpython-{PBS_CPYTHON}-{PBS_RELEASE}-linux-x64.tar.gz",
        "uv_platform": "linux",
        "site_packages": f"python/lib/python{PYTHON_VERSION}/site-packages",
        "extension": "tar.gz",
    },
}

# Search path file of the embeddable package (the stdlib zip, the interpreter folder, then the
# worker packages). `import site` stays commented out: no user site-packages, no PYTHONPATH.
EMBED_PTH_NAME = "python313._pth"
EMBED_PTH = "python313.zip\r\n.\r\nLib\\site-packages\r\n# import site stays off on purpose\r\n"
# Folders of `uv pip install --target` that the bundle leaves out (console-script launchers).
_SKIPPED_DEP_DIRS = {"bin"}

_FIXED_ZIP_DATE = (2020, 1, 1, 0, 0, 0)


# ---------------------------------------------------------------- pure helpers


def sha256_hex(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def build_manifest(version: str, bundles: Mapping[str, bytes]) -> dict:
    """Manifest for ``bundles`` (file name -> archive bytes), sorted by file name."""
    return {
        "version": version,
        "bundles": [
            {"file": name, "sha256": sha256_hex(data), "size": len(data)}
            for name, data in sorted(bundles.items())
        ],
    }


def verify_bundle(data: bytes, entry: Mapping) -> bool:
    """True only when ``data`` has the size and SHA-256 recorded in ``entry``."""
    try:
        expected = str(entry["sha256"]).lower()
        size = int(entry["size"])
    except (KeyError, TypeError, ValueError):
        return False
    return len(data) == size and sha256_hex(data) == expected


def verify_bundle_dir(directory: Path) -> list[str]:
    """Check every file of ``directory/manifest.json``; return the problems found."""
    problems: list[str] = []
    try:
        manifest = json.loads((directory / "manifest.json").read_text("utf-8"))
        entries = manifest["bundles"]
    except (OSError, ValueError, KeyError, TypeError) as exc:
        return [f"manifest.json unreadable: {exc}"]
    for entry in entries:
        path = directory / str(entry.get("file", ""))
        if not path.is_file():
            problems.append(f"{entry.get('file')}: missing")
        elif not verify_bundle(path.read_bytes(), entry):
            problems.append(f"{entry.get('file')}: checksum or size mismatch")
    return problems


def worker_version() -> str:
    text = (WORKER_DIR / "pyproject.toml").read_text("utf-8")
    match = re.search(r'^version\s*=\s*"([^"]+)"', text, re.MULTILINE)
    if not match:
        raise SystemExit("worker/pyproject.toml has no version")
    return match.group(1)


def agent_version() -> str:
    """``VERSION`` of ``worker/cli/agent.py``: what a running agent reports as its Agent_Version."""
    text = (WORKER_DIR / "cli" / "agent.py").read_text("utf-8")
    match = re.search(r'^VERSION\s*=\s*"([^"]+)"', text, re.MULTILINE)
    if not match:
        raise SystemExit("worker/cli/agent.py has no VERSION")
    return match.group(1)


def stamped_version() -> str:
    """The version of the bundles and of the manifest. It must be the one the agent inside reports.

    An agent updates itself to a manifest version higher than its own, so the number in
    ``worker/pyproject.toml`` and the ``VERSION`` of ``worker/cli/agent.py`` are raised together whenever a
    change has to reach the workers. Building with two different numbers would give a bundle that updates
    itself again and again (manifest higher than the agent) or never (equal).
    """
    declared, running = worker_version(), agent_version()
    if declared != running:
        raise SystemExit(
            f"worker/pyproject.toml says {declared} but worker/cli/agent.py VERSION says {running}: "
            "raise both to the same number before building"
        )
    return declared


# -------------------------------------------------------------------- download


def fetch_python(platform: str, cache: Path) -> bytes:
    """Download (or reuse from cache) the pinned archive and check its SHA-256."""
    spec = PLATFORMS[platform]
    cache.mkdir(parents=True, exist_ok=True)
    path = cache / spec["cache_name"]
    if path.is_file() and sha256_hex(path.read_bytes()) == spec["sha256"]:
        return path.read_bytes()
    print(f"[{platform}] downloading {spec['url']}")
    with urllib.request.urlopen(spec["url"], timeout=120) as response:  # noqa: S310 (pinned https URL)
        data = response.read()
    actual = sha256_hex(data)
    if actual != spec["sha256"]:
        raise SystemExit(f"[{platform}] SHA-256 mismatch: expected {spec['sha256']}, got {actual}")
    path.write_bytes(data)
    return data


def install_dependencies(platform: str, target: Path) -> None:
    uv = shutil.which("uv")
    if not uv:
        raise SystemExit("uv not found in PATH (https://docs.astral.sh/uv/)")
    cmd = [
        uv, "pip", "install",
        "--target", str(target),
        "--python-platform", PLATFORMS[platform]["uv_platform"],
        "--python-version", PYTHON_VERSION,
        "--only-binary", ":all:",
        "--no-deps",
        "--link-mode=copy",
        "-r", str(WORKER_DIR / "requirements.txt"),
    ]
    print(f"[{platform}] " + " ".join(cmd[1:]))
    subprocess.run(cmd, check=True)


# -------------------------------------------------------------------- archives


def _added_files(root: Path, prefix: str, skip_top: frozenset[str] = frozenset()) -> list[tuple[str, Path]]:
    """Regular files under ``root`` as (archive name, path), sorted, without bytecode caches.

    Files whose first path component is in ``skip_top`` are left out.
    """
    out = []
    for path in sorted(root.rglob("*")):
        rel = path.relative_to(root)
        if rel.parts and rel.parts[0] in skip_top:
            continue
        if path.is_file() and "__pycache__" not in path.parts and path.suffix != ".pyc":
            out.append((f"{prefix}/{rel.as_posix()}", path))
    return out


def _collect_additions(platform: str, deps: Path) -> list[tuple[str, Path]]:
    site = PLATFORMS[platform]["site_packages"]
    files = _added_files(deps, site, frozenset(_SKIPPED_DEP_DIRS))
    for package in ("cli", "runtimes"):
        files += _added_files(WORKER_DIR / package, f"{site}/{package}")
    return files


def _check_no_duplicates(names: list[str]) -> None:
    seen: set[str] = set()
    for name in names:
        if name in seen:
            raise SystemExit(f"duplicate archive entry: {name}")
        seen.add(name)


def build_zip(source: zipfile.ZipFile, additions: list[tuple[str, Path]]) -> bytes:
    """Windows bundle from the embeddable package.

    Every member goes under ``python/`` unchanged, except ``python313._pth``, which is replaced
    by ``EMBED_PTH``. Then ``python/pleiades-worker.exe`` (copy of the signed ``python.exe``),
    ``python/pleiades-workerw.exe`` (copy of the signed, windowless ``pythonw.exe``) and
    the additions.
    """
    buf = io.BytesIO()
    names: list[str] = []
    exe_data: bytes | None = None
    exew_data: bytes | None = None
    pth_found = False

    def write(zf: zipfile.ZipFile, name: str, data: bytes) -> None:
        info = zipfile.ZipInfo(name, _FIXED_ZIP_DATE)
        info.compress_type = zipfile.ZIP_DEFLATED
        info.external_attr = 0o644 << 16
        zf.writestr(info, data)
        names.append(name)

    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for member in sorted(source.infolist(), key=lambda m: m.filename):
            if member.is_dir():
                continue
            if "/" in member.filename or "\\" in member.filename or member.filename.startswith("."):
                raise SystemExit(f"unexpected member in the embeddable package: {member.filename}")
            data = source.read(member)
            if member.filename == "python.exe":
                exe_data = data
            if member.filename == "pythonw.exe":
                exew_data = data
            if member.filename == EMBED_PTH_NAME:
                pth_found = True
                data = EMBED_PTH.encode("ascii")
            write(zf, f"python/{member.filename}", data)
        if exe_data is None:
            raise SystemExit("python.exe not found in the embeddable package")
        if exew_data is None:
            raise SystemExit("pythonw.exe not found in the embeddable package")
        if not pth_found:
            raise SystemExit(f"{EMBED_PTH_NAME} not found in the embeddable package")
        write(zf, "python/pleiades-worker.exe", exe_data)
        write(zf, "python/pleiades-workerw.exe", exew_data)
        for name, path in additions:
            write(zf, name, path.read_bytes())
    _check_no_duplicates(names)
    return buf.getvalue()


def build_targz(source: tarfile.TarFile, additions: list[tuple[str, Path]]) -> bytes:
    """Linux bundle: interpreter members (symlinks kept), then additions."""
    raw = io.BytesIO()
    names: list[str] = []
    with gzip.GzipFile(fileobj=raw, mode="wb", mtime=0, compresslevel=9) as gz:
        with tarfile.open(fileobj=gz, mode="w", format=tarfile.PAX_FORMAT) as out:
            for member in source:
                data = source.extractfile(member) if member.isfile() else None
                out.addfile(member, data)
                names.append(member.name)
            for name, path in additions:
                info = tarfile.TarInfo(name)
                content = path.read_bytes()
                info.size = len(content)
                info.mode = 0o644
                info.mtime = 0
                info.uname = info.gname = ""
                out.addfile(info, io.BytesIO(content))
                names.append(name)
    _check_no_duplicates(names)
    return raw.getvalue()


def build_platform(platform: str, version: str, cache: Path) -> tuple[str, bytes]:
    spec = PLATFORMS[platform]
    python_archive = fetch_python(platform, cache)
    with tempfile.TemporaryDirectory(prefix="pleiades-bundle-") as tmp:
        deps = Path(tmp) / "site-packages"
        install_dependencies(platform, deps)
        additions = _collect_additions(platform, deps)
        if platform == "windows-x64":
            with zipfile.ZipFile(io.BytesIO(python_archive)) as source:
                data = build_zip(source, additions)
        else:
            with tarfile.open(fileobj=io.BytesIO(python_archive), mode="r:gz") as source:
                data = build_targz(source, additions)
    return f"pleiades-worker-{version}-{platform}.{spec['extension']}", data


def build_all(platforms: list[str], out: Path, cache: Path) -> dict:
    version = stamped_version()
    out.mkdir(parents=True, exist_ok=True)
    bundles: dict[str, bytes] = {}
    for platform in platforms:
        name, data = build_platform(platform, version, cache)
        (out / name).write_bytes(data)
        bundles[name] = data
        print(f"[{platform}] {name}: {len(data)} bytes")
    manifest = build_manifest(version, bundles)
    (out / "manifest.json").write_text(json.dumps(manifest, indent=2) + "\n", "utf-8")
    problems = verify_bundle_dir(out)
    if problems:
        raise SystemExit("verification failed: " + "; ".join(problems))
    return manifest


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--platform", choices=sorted(PLATFORMS), action="append",
                        help="platform to build (repeatable; default: all)")
    parser.add_argument("--out", type=Path, default=DEFAULT_OUT, help=f"output directory (default: {DEFAULT_OUT})")
    parser.add_argument("--cache", type=Path, default=None,
                        help="download cache (default: <out>/../worker-bundles-cache)")
    parser.add_argument("--verify", action="store_true", help="only verify manifest.json and the files in --out")
    args = parser.parse_args(argv)

    if args.verify:
        problems = verify_bundle_dir(args.out)
        for problem in problems:
            print(problem, file=sys.stderr)
        return 1 if problems else 0

    cache = args.cache or args.out.parent / "worker-bundles-cache"
    manifest = build_all(args.platform or sorted(PLATFORMS), args.out, cache)
    print(json.dumps(manifest, indent=2))
    return 0


if __name__ == "__main__":
    sys.exit(main())
