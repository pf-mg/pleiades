"""Install the pinned llama.cpp build side by side and switch the ``current`` pointer.

Flow: download -> SHA-256 check against the Runtime_Pin -> extract into a
new version directory -> start check -> switch ``current``. A hash mismatch
deletes the asset and nothing is extracted. A failed start check removes the
new directory and leaves ``current`` unchanged.

Network access is injected (``fetch``) so tests never download anything.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
import tarfile
import time
import zipfile
from dataclasses import dataclass
from pathlib import Path
from typing import Callable

PIN_PATH = Path(__file__).with_name("llamacpp_pin.json")
CURRENT_POINTER = "current"
VERSIONS_DIR = "versions"
BUILDS_DIR = "builds"  # named builds live in ``<root>/builds/<variant>/`` with their own ``current`` pointer
OFFICIAL = "official"
DOWNLOADS_DIR = "downloads"
_SHA256_RE = re.compile(r"^[0-9a-f]{64}$")
_VARIANT_RE = re.compile(r"^[a-z0-9][a-z0-9._-]{0,63}$")


class InstallError(Exception):
    """Base error for the llama.cpp installer. ``code`` is the Error_Code the Worker reports."""

    code = "llamacpp_install_failed"


class UnknownVariantError(InstallError):
    """The named build is not in the pin file."""

    code = "llamacpp_variant_unknown"


class VariantUnsupportedError(InstallError):
    """The named build has no asset for this operating system and driver."""

    code = "llamacpp_variant_unsupported"


class UnsetHashError(InstallError):
    """The pin has no usable SHA-256 for an asset."""

    code = "llamacpp_hash_unset"


class HashMismatchError(InstallError):
    """The downloaded asset does not match the pinned SHA-256."""

    code = "llamacpp_hash_mismatch"


class StartCheckError(InstallError):
    """The new version failed its start check."""

    code = "llamacpp_start_check_failed"


@dataclass(frozen=True)
class PinAsset:
    name: str
    sha256: str | None
    url: str | None = None  # full URL; when unset the URL is built from the pin's base_url and tag


@dataclass(frozen=True)
class Pin:
    tag: str
    base_url: str
    assets: dict[str, tuple[PinAsset, ...]]

    def url_for(self, asset: PinAsset) -> str:
        if asset.url:
            return asset.url
        return f"{self.base_url.rstrip('/')}/{self.tag}/{asset.name}"


Fetch = Callable[[str, Path], None]
StartCheck = Callable[[Path], bool]


def load_pin(path: Path | None = None) -> Pin:
    data = json.loads((path or PIN_PATH).read_text(encoding="utf-8"))
    assets = {
        key: tuple(PinAsset(a["name"], a.get("sha256"), a.get("url")) for a in items)
        for key, items in data["assets"].items()
    }
    return Pin(tag=data["tag"], base_url=data["base_url"], assets=assets)


def load_variant_pin(name: str, path: Path | None = None) -> Pin:
    """Return the Pin of a named build (`variants` in the pin file); the default pin is not affected."""
    if not valid_variant_name(name):
        raise UnknownVariantError("unknown llama.cpp variant")
    data = json.loads((path or PIN_PATH).read_text(encoding="utf-8"))
    try:
        variant = (data.get("variants") or {})[name]
    except KeyError:
        raise UnknownVariantError(f"unknown llama.cpp variant: {name}") from None
    assets = {
        key: tuple(PinAsset(a["name"], a.get("sha256"), a.get("url")) for a in items)
        for key, items in variant["assets"].items()
    }
    return Pin(tag=variant["tag"], base_url=variant["base_url"], assets=assets)


def valid_variant_name(name: object) -> bool:
    """A build name is a short, lower-case token: it becomes a folder name, so nothing else is accepted."""
    return isinstance(name, str) and _VARIANT_RE.match(name) is not None


def variant_root(root: Path, name: str) -> Path:
    """The folder of a named build: ``<root>/builds/<name>``. The official build stays in ``root``."""
    if not valid_variant_name(name):
        raise UnknownVariantError("unknown llama.cpp variant")
    return root / BUILDS_DIR / name


def build_root(root: Path, variant: str | None) -> Path:
    return root if not variant or variant == OFFICIAL else variant_root(root, variant)


def _commit_of(tag: str) -> str:
    """The source commit in a version folder name such as ``<tag>-<commit>-windows-cuda12``; empty when there is none."""
    match = re.search(r"-([0-9a-f]{7,40})-(?:windows|linux)-cuda\d+$", tag)
    return match.group(1) if match else ""


def installed_builds(root: Path) -> list[dict[str, str]]:
    """``{variant, version, commit}`` of the official build and of every named build that has a ``current`` version."""
    found: list[dict[str, str]] = []
    official = get_current(root)
    if official is not None:
        found.append({"variant": OFFICIAL, "version": official.name, "commit": ""})
    base = root / BUILDS_DIR
    if base.is_dir():
        for child in sorted(base.iterdir()):
            current = get_current(child) if child.is_dir() and valid_variant_name(child.name) else None
            if current is not None:
                found.append({"variant": child.name, "version": current.name, "commit": _commit_of(current.name)})
    return found


def is_hash_set(value: str | None) -> bool:
    return bool(value) and _SHA256_RE.match(value.strip().lower()) is not None


def asset_key(os_name: str, cuda_build: str) -> str:
    """Return the pin key, e.g. ``windows-cuda12``."""
    return f"{os_name}-{cuda_build}"


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def verify_asset(path: Path, expected: str | None) -> None:
    """Check ``path`` against ``expected``; delete the file on mismatch."""
    if not is_hash_set(expected):
        raise UnsetHashError(f"no pinned SHA-256 for {path.name}")
    if sha256_file(path) != expected.strip().lower():  # type: ignore[union-attr]
        path.unlink(missing_ok=True)
        raise HashMismatchError(f"SHA-256 mismatch for {path.name}; asset deleted")


def _check_member(dest: Path, name: str) -> None:
    target = (dest / name).resolve()
    if target != dest.resolve() and dest.resolve() not in target.parents:
        raise InstallError(f"unsafe path in archive: {name}")


def extract_archive(archive: Path, dest: Path) -> None:
    """Extract a zip or tar archive, refusing paths that escape ``dest``."""
    dest.mkdir(parents=True, exist_ok=True)
    if archive.name.endswith(".zip"):
        with zipfile.ZipFile(archive) as zf:
            for name in zf.namelist():
                _check_member(dest, name)
            zf.extractall(dest)
    elif archive.name.endswith((".tar.gz", ".tgz")):
        with tarfile.open(archive, "r:gz") as tf:
            for member in tf.getmembers():
                _check_member(dest, member.name)
                if member.issym() or member.islnk():
                    _check_member(dest, os.path.join(os.path.dirname(member.name), member.linkname))
            tf.extractall(dest)  # members validated above
    else:
        raise InstallError(f"unsupported archive type: {archive.name}")


def get_current(root: Path) -> Path | None:
    pointer = root / CURRENT_POINTER
    if not pointer.is_file():
        return None
    name = pointer.read_text(encoding="utf-8").strip()
    target = root / VERSIONS_DIR / name
    return target if name and target.is_dir() else None


def _replace_dir(src: Path, dst: Path, attempts: int = 10, delay: float = 0.5, sleep: Callable[[float], None] = time.sleep) -> None:
    """``os.replace`` that retries for a few seconds: on Windows an antivirus scan of the new executable can hold a
    handle for a moment after the start check, and the rename then fails with access denied."""
    for attempt in range(attempts):
        try:
            os.replace(src, dst)
            return
        except PermissionError:
            if attempt == attempts - 1:
                raise
            sleep(delay)


def _switch_current(root: Path, version_name: str) -> None:
    tmp = root / (CURRENT_POINTER + ".tmp")
    tmp.write_text(version_name, encoding="utf-8")
    os.replace(tmp, root / CURRENT_POINTER)


def install(
    pin: Pin,
    key: str,
    root: Path,
    fetch: Fetch,
    start_check: StartCheck,
) -> Path:
    """Install the pinned build for ``key`` and switch ``current`` if it starts.

    Returns the new version directory. Raises ``InstallError`` subclasses
    without changing ``current`` on any failure.
    """
    assets = pin.assets.get(key)
    if not assets:
        raise InstallError(f"no pinned asset for {key}")
    # Refuse before any download when a hash is unset.
    for asset in assets:
        if not is_hash_set(asset.sha256):
            raise UnsetHashError(f"no pinned SHA-256 for {asset.name}")

    version_name = f"{pin.tag}-{key}"
    final = root / VERSIONS_DIR / version_name
    if final.is_dir() and get_current(root) == final:
        return final

    downloads = root / DOWNLOADS_DIR
    downloads.mkdir(parents=True, exist_ok=True)
    staging = root / VERSIONS_DIR / (version_name + ".new")
    shutil.rmtree(staging, ignore_errors=True)
    try:
        for asset in assets:
            archive = downloads / asset.name
            fetch(pin.url_for(asset), archive)
            verify_asset(archive, asset.sha256)  # before extraction
            extract_archive(archive, staging)
        if not start_check(staging):
            raise StartCheckError(f"start check failed for {version_name}")
        shutil.rmtree(final, ignore_errors=True)
        _replace_dir(staging, final)
    except BaseException:
        shutil.rmtree(staging, ignore_errors=True)
        raise
    _switch_current(root, version_name)
    return final
