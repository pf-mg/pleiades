"""Property 15: Artifact verification.

**Validates: Requirements 2.4, 2.5, 10.7**

A download is accepted iff the asset is pinned and its SHA-256 equals the
pinned value; any single-byte change is rejected; unset hashes are refused
before any download; archive members that escape the target are refused.
Archives are built in temp dirs and the fetch is injected (no network).
"""
from __future__ import annotations

import hashlib
import io
import shutil
import tempfile
import zipfile
from pathlib import Path

import pytest
from hypothesis import given, settings, strategies as st

from worker.runtimes.llamacpp_install import (
    HashMismatchError,
    InstallError,
    Pin,
    PinAsset,
    UnsetHashError,
    get_current,
    install,
    verify_asset,
)

KEY = "linux-cpu"
NAME = "build.zip"
SETTINGS = settings(max_examples=40, deadline=None)


def _sha(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def _zip(members: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, content in members.items():
            zf.writestr(zipfile.ZipInfo(name), content)
    return buf.getvalue()


def _pin(sha: str | None) -> Pin:
    return Pin(tag="b1", base_url="https://example.invalid/dl", assets={KEY: (PinAsset(NAME, sha),)})


def _fetcher(data: bytes, calls: list[str]):
    def fetch(url: str, dest: Path) -> None:
        calls.append(url)
        dest.write_bytes(data)

    return fetch


class _Tmp:
    def __enter__(self) -> Path:
        self.path = Path(tempfile.mkdtemp(prefix="artifact-prop-"))
        return self.path

    def __exit__(self, *exc) -> None:
        shutil.rmtree(self.path, ignore_errors=True)


@SETTINGS
@given(data=st.binary(max_size=2048), pinned=st.binary(max_size=2048))
def test_verify_accepts_iff_hash_equal(data: bytes, pinned: bytes) -> None:
    with _Tmp() as tmp:
        f = tmp / "a.bin"
        f.write_bytes(data)
        if _sha(data) == _sha(pinned):
            verify_asset(f, _sha(pinned))
            assert f.exists()
        else:
            with pytest.raises(HashMismatchError):
                verify_asset(f, _sha(pinned))
            assert not f.exists()


@SETTINGS
@given(data=st.binary(min_size=1, max_size=2048), idx=st.integers(min_value=0), flip=st.integers(1, 255))
def test_single_byte_change_is_rejected(data: bytes, idx: int, flip: int) -> None:
    pos = idx % len(data)
    changed = bytearray(data)
    changed[pos] ^= flip
    with _Tmp() as tmp:
        f = tmp / "a.bin"
        f.write_bytes(data)
        verify_asset(f, _sha(data))
        f.write_bytes(bytes(changed))
        with pytest.raises(HashMismatchError):
            verify_asset(f, _sha(data))


@SETTINGS
@given(
    content=st.binary(max_size=512),
    tamper=st.booleans(),
    upper=st.booleans(),
)
def test_install_accepts_only_matching_archive(content: bytes, tamper: bool, upper: bool) -> None:
    archive = _zip({"bin/server": content})
    served = archive + b"x" if tamper else archive
    pinned = _sha(archive).upper() if upper else _sha(archive)
    with _Tmp() as root:
        calls: list[str] = []
        starts: list[Path] = []

        def start_check(p: Path) -> bool:
            starts.append(p)
            return True

        if tamper:
            with pytest.raises(HashMismatchError):
                install(_pin(pinned), KEY, root, _fetcher(served, calls), start_check)
            # hash checked before extraction: nothing extracted, asset deleted
            assert not starts
            assert get_current(root) is None
            assert not (root / "downloads" / NAME).exists()
            assert not any((root / "versions").glob("*")) if (root / "versions").exists() else True
        else:
            final = install(_pin(pinned), KEY, root, _fetcher(served, calls), start_check)
            assert (final / "bin" / "server").read_bytes() == content
            assert get_current(root) == final


@SETTINGS
@given(bad=st.sampled_from([None, "", "   ", "TODO", "abc", "g" * 64, "a" * 63, "a" * 65]))
def test_unset_or_malformed_hash_refused_before_download(bad: str | None) -> None:
    with _Tmp() as root:
        calls: list[str] = []
        with pytest.raises(UnsetHashError):
            install(_pin(bad), KEY, root, _fetcher(b"data", calls), lambda p: True)
        assert calls == []
        assert get_current(root) is None


@SETTINGS
@given(other=st.text(alphabet="abcdefgh-", min_size=1, max_size=10))
def test_unpinned_asset_key_refused(other: str) -> None:
    if other == KEY:
        return
    with _Tmp() as root:
        calls: list[str] = []
        with pytest.raises(InstallError):
            install(_pin(_sha(b"x")), other, root, _fetcher(b"x", calls), lambda p: True)
        assert calls == []


@SETTINGS
@given(
    depth=st.integers(1, 4),
    leaf=st.text(alphabet="abcxyz", min_size=1, max_size=8),
    content=st.binary(max_size=64),
)
def test_path_escape_refused_even_with_valid_hash(depth: int, leaf: str, content: bytes) -> None:
    evil = "../" * depth + leaf
    archive = _zip({"ok.txt": b"ok", evil: content})
    with _Tmp() as root:
        calls: list[str] = []
        with pytest.raises(InstallError):
            install(_pin(_sha(archive)), KEY, root, _fetcher(archive, calls), lambda p: True)
        assert get_current(root) is None
        # nothing was written outside the staging/version tree
        escaped = [p for p in root.parent.glob(leaf) if p.is_file() and p.read_bytes() == content and p.parent == root.parent]
        assert escaped == []
        assert not (root / "versions" / "b1-linux-cpu").exists()
