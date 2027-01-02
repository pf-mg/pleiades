import hashlib
import json
import zipfile
from pathlib import Path

import pytest

from worker.runtimes import llamacpp_install as li


def _make_zip(path: Path, members: dict[str, bytes]) -> str:
    with zipfile.ZipFile(path, "w") as zf:
        for name, data in members.items():
            zf.writestr(name, data)
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _setup(tmp_path, sha=None):
    src = tmp_path / "src.zip"
    real = _make_zip(src, {"llama-server.exe": b"bin"})
    pin = li.Pin(
        tag="b1",
        base_url="https://example.invalid/dl",
        assets={"windows-cuda12": (li.PinAsset("a.zip", sha or real),)},
    )

    def fetch(url, dest):
        dest.write_bytes(src.read_bytes())

    return pin, fetch, tmp_path / "root"


def test_pin_file_has_all_hashes_set():
    pin = li.load_pin()
    assert pin.tag
    for key, items in pin.assets.items():
        assert items
        assert all(li.is_hash_set(a.sha256) for a in items), key


def test_install_switches_current_after_start_check(tmp_path):
    pin, fetch, root = _setup(tmp_path)
    out = li.install(pin, "windows-cuda12", root, fetch, lambda d: (d / "llama-server.exe").exists())
    assert li.get_current(root) == out
    assert (out / "llama-server.exe").read_bytes() == b"bin"


def test_hash_mismatch_deletes_asset_and_extracts_nothing(tmp_path):
    pin, fetch, root = _setup(tmp_path, sha="0" * 64)
    with pytest.raises(li.HashMismatchError):
        li.install(pin, "windows-cuda12", root, fetch, lambda d: True)
    assert not (root / "downloads" / "a.zip").exists()
    assert not (root / "versions").exists() or not list((root / "versions").iterdir())
    assert li.get_current(root) is None


@pytest.mark.parametrize("value", [None, "", "UNSET"])
def test_unset_hash_refused_before_download(tmp_path, value):
    pin = li.Pin("b1", "https://example.invalid", {"k": (li.PinAsset("a.zip", value),)})
    calls = []
    with pytest.raises(li.UnsetHashError):
        li.install(pin, "k", tmp_path, lambda u, d: calls.append(u), lambda d: True)
    assert calls == []


def test_failed_start_check_keeps_previous_current(tmp_path):
    pin, fetch, root = _setup(tmp_path)
    old = li.install(pin, "windows-cuda12", root, fetch, lambda d: True)
    pin2 = li.Pin("b2", pin.base_url, pin.assets)
    with pytest.raises(li.StartCheckError):
        li.install(pin2, "windows-cuda12", root, fetch, lambda d: False)
    assert li.get_current(root) == old
    assert not (root / "versions" / "b2-windows-cuda12.new").exists()
    assert not (root / "versions" / "b2-windows-cuda12").exists()


def test_new_version_installs_beside_old(tmp_path):
    pin, fetch, root = _setup(tmp_path)
    old = li.install(pin, "windows-cuda12", root, fetch, lambda d: True)
    new = li.install(li.Pin("b2", pin.base_url, pin.assets), "windows-cuda12", root, fetch, lambda d: True)
    assert old.is_dir() and new.is_dir() and old != new
    assert li.get_current(root) == new


def test_archive_path_traversal_refused(tmp_path):
    bad = tmp_path / "bad.zip"
    _make_zip(bad, {"../evil.txt": b"x"})
    with pytest.raises(li.InstallError):
        li.extract_archive(bad, tmp_path / "out")
    assert not (tmp_path / "evil.txt").exists()


def test_pin_json_loads(tmp_path):
    p = tmp_path / "p.json"
    p.write_text(json.dumps({"tag": "t", "base_url": "u", "assets": {"k": [{"name": "n"}]}}))
    assert li.load_pin(p).assets["k"][0].sha256 is None


def test_variant_pin_has_hashes_and_explicit_urls_and_default_pin_is_unchanged():
    default = li.load_pin()
    variant = li.load_variant_pin("loyal-explicit-post")
    assert default.tag == "b13876"
    assert variant.tag != default.tag
    assert set(variant.assets) == set(default.assets)
    for key, items in variant.assets.items():
        assert len(items) == 2, key
        assert all(li.is_hash_set(a.sha256) and a.url and a.url.startswith("https://") for a in items), key
        assert variant.url_for(items[0]) == items[0].url
        # the cudart archive is the official one of the default pin
        assert items[1].sha256 == default.assets[key][1].sha256


def test_unknown_variant_is_refused_and_asset_without_url_uses_base_url():
    with pytest.raises(li.InstallError):
        li.load_variant_pin("nope")
    pin = li.Pin("t1", "https://example.invalid/dl/", {"k": (li.PinAsset("a.zip", None),)})
    assert pin.url_for(pin.assets["k"][0]) == "https://example.invalid/dl/t1/a.zip"
