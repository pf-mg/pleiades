"""``verify_bundle`` accepts exactly the bytes whose SHA-256 and size match the manifest entry
built by ``build_manifest``; any single-byte change, truncation or extension is refused.

"""

from __future__ import annotations

import importlib.util
import json
import tempfile
from pathlib import Path

from hypothesis import HealthCheck, given, settings, strategies as st

_SCRIPT = Path(__file__).resolve().parents[2] / "scripts" / "build-worker-bundle.py"
_spec = importlib.util.spec_from_file_location("build_worker_bundle", _SCRIPT)
bundle = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(bundle)

_NAME = "pleiades-worker-1.0.0-linux-x64.tar.gz"
_data = st.binary(min_size=0, max_size=512)
_SETTINGS = settings(max_examples=100, deadline=None, suppress_health_check=[HealthCheck.function_scoped_fixture])


def _entry(data: bytes) -> dict:
    return bundle.build_manifest("1.0.0", {_NAME: data})["bundles"][0]


@_SETTINGS
@given(data=_data)
def test_accepts_original_bytes(data: bytes) -> None:
    entry = _entry(data)
    assert entry["size"] == len(data)
    assert bundle.verify_bundle(data, entry)


@_SETTINGS
@given(data=st.binary(min_size=1, max_size=512), index=st.integers(min_value=0), delta=st.integers(1, 255))
def test_rejects_single_byte_change(data: bytes, index: int, delta: int) -> None:
    entry = _entry(data)
    i = index % len(data)
    changed = bytearray(data)
    changed[i] = (changed[i] + delta) % 256
    assert not bundle.verify_bundle(bytes(changed), entry)


@_SETTINGS
@given(data=st.binary(min_size=1, max_size=512), cut=st.integers(min_value=1))
def test_rejects_truncation(data: bytes, cut: int) -> None:
    entry = _entry(data)
    assert not bundle.verify_bundle(data[: len(data) - (1 + cut % len(data))], entry)


@_SETTINGS
@given(data=_data, extra=st.binary(min_size=1, max_size=64))
def test_rejects_extension(data: bytes, extra: bytes) -> None:
    entry = _entry(data)
    assert not bundle.verify_bundle(data + extra, entry)


@_SETTINGS
@given(data=_data, other=_data)
def test_accepts_exactly_matching_bytes(data: bytes, other: bytes) -> None:
    entry = _entry(data)
    assert bundle.verify_bundle(other, entry) == (other == data)


@_SETTINGS
@given(data=_data, wrong_size=st.integers(0, 1024))
def test_size_mismatch_rejected_even_with_right_hash(data: bytes, wrong_size: int) -> None:
    entry = dict(_entry(data), size=wrong_size)
    assert bundle.verify_bundle(data, entry) == (wrong_size == len(data))


@_SETTINGS
@given(bundles=st.dictionaries(st.text("abcdef", min_size=1, max_size=6).map(lambda s: s + ".bin"), _data,
                               min_size=1, max_size=3),
       victim=st.integers(min_value=0), mode=st.sampled_from(["ok", "flip", "truncate", "extend", "missing"]))
def test_verify_bundle_dir(bundles: dict, victim: int, mode: str) -> None:
    manifest = bundle.build_manifest("1.0.0", bundles)
    names = [e["file"] for e in manifest["bundles"]]
    target = names[victim % len(names)]
    with tempfile.TemporaryDirectory() as tmp:
        directory = Path(tmp)
        (directory / "manifest.json").write_text(json.dumps(manifest), "utf-8")
        for name, data in bundles.items():
            content = data
            if name == target:
                if mode == "flip" and data:
                    content = bytes([data[0] ^ 0xFF]) + data[1:]
                elif mode == "truncate" and data:
                    content = data[:-1]
                elif mode == "extend":
                    content = data + b"\x00"
            if name == target and mode == "missing":
                continue
            (directory / name).write_bytes(content)
        problems = bundle.verify_bundle_dir(directory)
    broken = mode == "missing" or (mode in ("flip", "truncate") and bool(bundles[target])) or mode == "extend"
    if broken:
        assert len(problems) == 1 and problems[0].startswith(target)
    else:
        assert problems == []
