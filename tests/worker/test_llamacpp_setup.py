"""The real llama.cpp install pieces: asset choice, refusals, HTTPS download limits, start check, CLI and preference.

No test downloads anything: the network is a ``httpx.MockTransport`` or an injected ``fetch``.
"""
from __future__ import annotations

import hashlib
import subprocess
import zipfile
from pathlib import Path

import httpx
import pytest
from hypothesis import given, strategies as st

from cli import commands, state
from runtimes import llamacpp_setup as setup
from runtimes.llamacpp_install import InstallError, Pin, PinAsset, get_current, load_pin
from runtimes.preference import RUNTIME_PREFERENCE, choose_runtime


def _zip(path: Path, members: dict[str, bytes]) -> bytes:
    with zipfile.ZipFile(path, "w") as zf:
        for name, data in members.items():
            zf.writestr(name, data)
    return path.read_bytes()


def _pin(tmp_path: Path) -> tuple[Pin, dict[str, bytes]]:
    llama = _zip(tmp_path / "a.zip", {"build/llama-server.exe": b"exe", "build/ggml.dll": b"dll"})
    cudart = _zip(tmp_path / "b.zip", {"cudart64_13.dll": b"rt"})
    assets = {
        "windows-cuda13": (
            PinAsset("llama-win.zip", hashlib.sha256(llama).hexdigest()),
            PinAsset("cudart-win.zip", hashlib.sha256(cudart).hexdigest()),
        )
    }
    return Pin("b1", "https://example.org/releases/download", assets), {"llama-win.zip": llama, "cudart-win.zip": cudart}


def test_the_pin_file_has_a_hash_for_every_asset_of_every_key():
    pin = load_pin()
    assert set(pin.assets) == {"linux-cuda12", "linux-cuda13", "windows-cuda12", "windows-cuda13"}
    for assets in pin.assets.values():
        assert len(assets) == 2 and all(len(a.sha256 or "") == 64 for a in assets)


def test_the_asset_key_follows_the_system_and_the_driver():
    assert setup.select_asset_key("621.47", "windows") == "windows-cuda13"
    assert setup.select_asset_key("551.61", "linux") == "linux-cuda12"
    for driver in (None, "", "not-a-version", "450.80"):
        with pytest.raises(setup.SetupRefused):
            setup.select_asset_key(driver, "windows")


def test_only_64_bit_windows_and_linux_are_supported():
    assert setup.os_name("win32", "AMD64") == "windows"
    assert setup.os_name("linux", "x86_64") == "linux"
    for name, machine in (("darwin", "x86_64"), ("linux", "aarch64"), ("win32", "ARM64")):
        with pytest.raises(setup.SetupRefused):
            setup.os_name(name, machine)


def test_the_driver_is_read_from_nvidia_smi_and_missing_means_none():
    ok = subprocess.CompletedProcess([], 0, stdout="621.47\n621.47\n", stderr="")
    assert setup.read_nvidia_driver(run=lambda *a, **k: ok, which=lambda n: "nvidia-smi") == "621.47"
    assert setup.read_nvidia_driver(run=lambda *a, **k: ok, which=lambda n: None) is None
    failed = subprocess.CompletedProcess([], 9, stdout="", stderr="no driver")
    assert setup.read_nvidia_driver(run=lambda *a, **k: failed, which=lambda n: "nvidia-smi") is None

    def boom(*a, **k):
        raise subprocess.TimeoutExpired("nvidia-smi", 1)

    assert setup.read_nvidia_driver(run=boom, which=lambda n: "nvidia-smi") is None


def test_no_driver_refuses_before_any_download(tmp_path):
    calls = []
    with pytest.raises(setup.SetupRefused):
        setup.install_llamacpp(
            tmp_path / "root", fetch=lambda url, dest: calls.append(url), read_driver=lambda: None, system="windows"
        )
    assert calls == [] and not (tmp_path / "root").exists()


def test_install_downloads_the_pinned_assets_checks_them_and_switches_current(tmp_path):
    pin, payload = _pin(tmp_path)
    urls: list[str] = []

    def fetch(url: str, dest: Path) -> None:
        urls.append(url)
        dest.write_bytes(payload[url.rsplit("/", 1)[1]])

    root = tmp_path / "llamacpp"
    version = setup.install_llamacpp(
        root, fetch=fetch, start_check=lambda d: setup.find_server(d) is not None, driver="621.47", system="windows", pin=pin
    )
    assert urls == ["https://example.org/releases/download/b1/llama-win.zip", "https://example.org/releases/download/b1/cudart-win.zip"]
    assert get_current(root) == version and version.name == "b1-windows-cuda13"
    assert setup.find_server(version) is not None


def test_a_corrupt_download_is_refused_and_current_stays_unset(tmp_path):
    pin, payload = _pin(tmp_path)

    def fetch(url: str, dest: Path) -> None:
        dest.write_bytes(b"tampered")

    root = tmp_path / "llamacpp"
    with pytest.raises(InstallError):
        setup.install_llamacpp(root, fetch=fetch, start_check=lambda d: True, driver="621.47", system="windows", pin=pin)
    assert get_current(root) is None


def _client(handler, **kwargs) -> httpx.Client:
    return httpx.Client(transport=httpx.MockTransport(handler), **kwargs)


def test_https_fetch_streams_to_disk(tmp_path):
    client = _client(lambda request: httpx.Response(200, content=b"x" * 5000))
    dest = tmp_path / "d" / "asset.zip"
    setup.https_fetch("https://example.org/a.zip", dest, client=client)
    assert dest.read_bytes() == b"x" * 5000 and not dest.with_name("asset.zip.part").exists()


def test_https_fetch_follows_https_redirects_but_never_leaves_https(tmp_path):
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "example.org":
            return httpx.Response(302, headers={"location": "https://cdn.example.net/a.zip"})
        return httpx.Response(200, content=b"ok")

    dest = tmp_path / "a.zip"
    setup.https_fetch("https://example.org/a.zip", dest, client=_client(handler))
    assert dest.read_bytes() == b"ok"
    downgrade = _client(lambda request: httpx.Response(302, headers={"location": "http://cdn.example.net/a.zip"}))
    with pytest.raises(setup.DownloadError):
        setup.https_fetch("https://example.org/a.zip", tmp_path / "b.zip", client=downgrade)
    with pytest.raises(setup.DownloadError):
        setup.https_fetch("http://example.org/a.zip", tmp_path / "c.zip", client=_client(lambda r: httpx.Response(200)))
    assert not (tmp_path / "b.zip").exists() and not (tmp_path / "c.zip").exists()


def test_https_fetch_enforces_the_size_limit_and_http_errors(tmp_path):
    big = _client(lambda request: httpx.Response(200, content=b"x" * 100))
    with pytest.raises(setup.DownloadError):
        setup.https_fetch("https://example.org/a.zip", tmp_path / "a.zip", max_bytes=10, client=big)
    chunked = _client(lambda request: httpx.Response(200, content=iter([b"x" * 8, b"x" * 8])))
    with pytest.raises(setup.DownloadError):
        setup.https_fetch("https://example.org/a.zip", tmp_path / "b.zip", max_bytes=10, client=chunked)
    with pytest.raises(setup.DownloadError):
        setup.https_fetch("https://example.org/a.zip", tmp_path / "c.zip", client=_client(lambda r: httpx.Response(404)))
    assert not list(tmp_path.iterdir())


def test_start_check_runs_version_with_a_timeout_and_reports_failure(tmp_path):
    (tmp_path / "bin").mkdir()
    exe = tmp_path / "bin" / "llama-server.exe"
    exe.write_bytes(b"x")
    seen = {}

    def fake_run(cmd, **kwargs):
        seen["cmd"], seen["timeout"] = cmd, kwargs["timeout"]
        return subprocess.CompletedProcess(cmd, 0, stdout="version: b1", stderr="")

    assert setup.run_start_check(tmp_path, run=fake_run, timeout=7) is True
    assert seen["cmd"] == [str(exe), "--version"] and seen["timeout"] == 7
    assert setup.run_start_check(tmp_path, run=lambda c, **k: subprocess.CompletedProcess(c, 1)) is False

    def slow(cmd, **kwargs):
        raise subprocess.TimeoutExpired(cmd, 1)

    assert setup.run_start_check(tmp_path, run=slow) is False
    assert setup.run_start_check(tmp_path / "empty", run=fake_run) is False


def test_cli_runtime_install_refuses_without_a_readable_nvidia_driver(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("PLEIADES_WORKER_HOME", str(tmp_path))
    monkeypatch.setattr(setup, "read_nvidia_driver", lambda *a, **k: None)
    monkeypatch.setattr(setup, "https_fetch", lambda *a, **k: pytest.fail("no download without a driver"))
    assert commands.main(["runtime", "install", "llamacpp"]) == 1
    assert "NVIDIA driver" in capsys.readouterr().err


def test_cli_runtime_install_uses_the_state_folder_by_default(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("PLEIADES_WORKER_HOME", str(tmp_path))
    pin, payload = _pin(tmp_path)

    def fetch(url: str, dest: Path) -> None:
        dest.write_bytes(payload[url.rsplit("/", 1)[1]])

    monkeypatch.setattr(setup, "https_fetch", fetch)
    monkeypatch.setattr(setup, "run_start_check", lambda d, *a, **k: True)
    monkeypatch.setattr(setup, "read_nvidia_driver", lambda *a, **k: "621.47")
    monkeypatch.setattr(setup, "os_name", lambda *a, **k: "windows")
    monkeypatch.setattr(setup, "load_pin", lambda: pin)
    assert commands.main(["runtime", "install", "llamacpp"]) == 0
    assert get_current(state.state_dir() / "llamacpp") is not None
    assert "is installed" in capsys.readouterr().out


def test_cli_runtime_install_reports_a_failed_download_and_keeps_going(tmp_path, monkeypatch, capsys):
    monkeypatch.setenv("PLEIADES_WORKER_HOME", str(tmp_path))
    monkeypatch.setattr(setup, "read_nvidia_driver", lambda *a, **k: "621.47")
    monkeypatch.setattr(setup, "os_name", lambda *a, **k: "windows")

    def fetch(url: str, dest: Path) -> None:
        raise setup.DownloadError("download failed with HTTP 503")

    monkeypatch.setattr(setup, "https_fetch", fetch)
    assert commands.main(["runtime", "install", "llamacpp", "--root", str(tmp_path / "lc")]) == 1
    assert "keeps using the runtimes it detects" in capsys.readouterr().err


def test_named_runtime_wins_and_an_unavailable_one_is_none():
    assert choose_runtime({"ollama", "vllm", "llamacpp"}, "vllm") == "vllm"
    assert choose_runtime({"ollama"}, "llamacpp") is None
    assert choose_runtime(set()) is None


def test_default_preference_is_llamacpp_then_ollama_then_vllm():
    assert RUNTIME_PREFERENCE == ("llamacpp", "ollama", "vllm")
    assert choose_runtime({"vllm", "ollama", "llamacpp"}) == "llamacpp"
    assert choose_runtime({"vllm", "ollama"}) == "ollama"
    assert choose_runtime({"vllm"}) == "vllm"


# Feature: distributed-inference-workers, Property: runtime preference. Validates: Requirements 1.1, 1.3
@given(st.sets(st.sampled_from(["llamacpp", "ollama", "vllm", "other"])), st.one_of(st.none(), st.sampled_from(["llamacpp", "ollama", "vllm", "other"])))
def test_property_choice_is_named_when_it_can_serve_else_the_first_preferred(can_serve, named):
    chosen = choose_runtime(can_serve, named)
    if named:
        assert chosen == (named if named in can_serve else None)
    else:
        expected = next((r for r in RUNTIME_PREFERENCE if r in can_serve), None)
        assert chosen == expected
