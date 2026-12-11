"""Security checks for local runtimes (Properties 23, 25, 27, 28, 29)."""
import json
import logging
import sys
from pathlib import Path

import pytest
import random
import string

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(Path(__file__).resolve().parent))

from cli import security  # noqa: E402
from runtimes.vllm import VllmRuntime  # noqa: E402
from cli.security import validate_ollama_security, validate_runtime_security  # noqa: E402
from fakes import FakeOllamaServer, FakeVllmServer  # noqa: E402


# --- Property 23: non-loopback hosts rejected ---------------------------------
@pytest.mark.parametrize("runtime", ["ollama", "vllm"])
@pytest.mark.parametrize(
    "host", ["0.0.0.0", "192.0.2.10", "198.51.100.7", "example.com", "localhost.example.org", "[::]"]
)
def test_non_loopback_host_rejected(runtime, host):
    report = validate_runtime_security(runtime, f"http://{host}:8001")
    assert report["host_allowed"] is False
    assert report["safe_to_use"] is False
    assert f"{runtime}_host_not_allowed" in report["warnings"]


def test_property_non_loopback_ipv4_never_safe():
    """**Validates: Requirements 8.1, 8.2**"""
    rng = random.Random(23)
    for _ in range(25):
        octets = tuple(rng.randint(0, 255) for _ in range(4))
        if octets == (127, 0, 0, 1):
            continue
        runtime = rng.choice(["ollama", "vllm"])
        report = validate_runtime_security(runtime, f"http://{'.'.join(map(str, octets))}:{rng.randint(1, 65535)}")
        assert report["safe_to_use"] is False
        assert report["host_allowed"] is False

def test_loopback_accepted_with_endpoint_up():
    with FakeOllamaServer(models=["m1"]) as srv:
        report = validate_runtime_security("ollama", srv.base_url)
    assert report["host_allowed"] and report["loopback_only"]
    assert report["endpoint_valid"] is True
    assert report["safe_to_use"] is True


def test_loopback_host_but_endpoint_down_is_not_safe():
    srv = FakeVllmServer().start()
    url = srv.base_url
    srv.stop()
    report = validate_runtime_security(VllmRuntime(url, api_key="k"), url, timeout=1)
    assert report["host_allowed"] is True
    assert report["safe_to_use"] is False


# --- Property 28 / 27: vLLM without key --------------------------------------
def test_vllm_without_key_warns_in_warn_only_mode():
    with FakeVllmServer(models=["m"]) as srv:
        report = validate_runtime_security(VllmRuntime(srv.base_url, api_key=""), srv.base_url, strict=False)
    assert "vllm_no_api_key" in report["warnings"]
    assert report["safe_to_use"] is True


def test_vllm_without_key_blocked_in_strict_mode():
    with FakeVllmServer(models=["m"]) as srv:
        report = validate_runtime_security(VllmRuntime(srv.base_url, api_key=""), srv.base_url, strict=True)
    assert "vllm_no_api_key" in report["warnings"]
    assert report["safe_to_use"] is False


def test_vllm_with_key_is_safe_in_strict_mode():
    with FakeVllmServer(models=["m"], api_key="sekret-123") as srv:
        report = validate_runtime_security(VllmRuntime(srv.base_url, api_key="sekret-123"), srv.base_url, strict=True)
    assert "vllm_no_api_key" not in report["warnings"]
    assert report["safe_to_use"] is True


def test_ollama_strict_does_not_require_key():
    with FakeOllamaServer(models=["m"]) as srv:
        report = validate_runtime_security("ollama", srv.base_url, strict=True)
    assert "vllm_no_api_key" not in report["warnings"]
    assert report["safe_to_use"] is True


# --- 401 -> vllm_auth_failed --------------------------------------------------
def test_wrong_key_yields_vllm_auth_failed():
    with FakeVllmServer(models=["m"], api_key="right-key") as srv:
        report = validate_runtime_security(VllmRuntime(srv.base_url, api_key="wrong-key"), srv.base_url)
    assert "vllm_auth_failed" in report["warnings"]
    assert report["endpoint_valid"] is False
    assert report["safe_to_use"] is False


def test_missing_key_against_protected_server_yields_auth_failed():
    with FakeVllmServer(models=["m"], api_key="right-key") as srv:
        report = validate_runtime_security(VllmRuntime(srv.base_url, api_key=""), srv.base_url)
    assert "vllm_auth_failed" in report["warnings"]
    assert report["safe_to_use"] is False


# --- Property 25: key never observable ---------------------------------------
def test_property_api_key_never_in_report_or_logs(caplog):
    """**Validates: Requirements 8.6**"""
    rng = random.Random(25)
    alphabet = string.ascii_lowercase + string.digits + "-_"
    for _ in range(8):
        key = "".join(rng.choice(alphabet) for _ in range(rng.randint(12, 40)))
        caplog.clear()
        with caplog.at_level(logging.DEBUG):
            with FakeVllmServer(models=["m"], api_key=key) as srv:
                ok = validate_runtime_security(VllmRuntime(srv.base_url, api_key=key), srv.base_url, strict=True)
            with FakeVllmServer(models=["m"], api_key=key + "x") as srv:
                bad = validate_runtime_security(VllmRuntime(srv.base_url, api_key=key), srv.base_url, strict=True)
        for report in (ok, bad):
            assert key not in json.dumps(report)
        assert key not in caplog.text

def test_key_not_in_repr_of_report_on_failure_paths():
    key = "topsecret-key-value"
    # connection failure path
    srv = FakeVllmServer().start()
    url = srv.base_url
    srv.stop()
    report = validate_runtime_security(VllmRuntime(url, api_key=key), url, timeout=1)
    assert key not in json.dumps(report)
    # non-loopback path
    report = validate_runtime_security(VllmRuntime("http://192.0.2.10:8001", api_key=key), "http://192.0.2.10:8001")
    assert key not in json.dumps(report)


# --- Property 29: process check failure ---------------------------------------
@pytest.mark.parametrize("runtime", ["ollama", "vllm"])
def test_process_check_failure_warns_without_blocking(monkeypatch, runtime):
    def boom(*a, **k):
        raise PermissionError("denied")

    monkeypatch.setattr(security.psutil, "net_connections", boom)
    if runtime == "ollama":
        srv, adapter = FakeOllamaServer(models=["m"]), runtime
    else:
        srv = FakeVllmServer(models=["m"], api_key="k")
        adapter = None
    with srv:
        if adapter is None:
            adapter = VllmRuntime(srv.base_url, api_key="k")
        report = validate_runtime_security(adapter, srv.base_url, strict=True)
    assert "process_check_unavailable:PermissionError" in report["warnings"]
    assert report["process_valid"] is False
    assert report["safe_to_use"] is True


def test_process_check_unavailable_when_listener_not_visible(monkeypatch):
    monkeypatch.setattr(security.psutil, "net_connections", lambda **k: [])
    with FakeOllamaServer(models=["m"]) as srv:
        report = validate_runtime_security("ollama", srv.base_url, strict=True)
    assert "process_check_unavailable" in report["warnings"]
    assert report["safe_to_use"] is True


def test_process_check_failure_does_not_rescue_unsafe_runtime(monkeypatch):
    def boom(*a, **k):
        raise OSError("x")

    monkeypatch.setattr(security.psutil, "net_connections", boom)
    report = validate_runtime_security("ollama", "http://192.0.2.10:11434")
    assert report["safe_to_use"] is False


# --- legacy wrapper -----------------------------------------------------------
def test_validate_ollama_security_legacy_shape():
    with FakeOllamaServer(models=["m"]) as srv:
        report = validate_ollama_security(srv.base_url)
    for field in (
        "ollama_url", "host_allowed", "loopback_only", "process_check_supported", "process_name",
        "process_valid", "tags_endpoint_valid", "safe_to_use", "warnings",
    ):
        assert field in report
    assert report["ollama_url"] == srv.base_url
    assert report["tags_endpoint_valid"] is True
    assert report["safe_to_use"] is True
    assert "endpoint_valid" not in report and "runtime" not in report


def test_validate_ollama_security_legacy_rejects_non_loopback():
    report = validate_ollama_security("http://192.0.2.10:11434")
    assert report["host_allowed"] is False
    assert report["safe_to_use"] is False
    assert "ollama_host_not_allowed" in report["warnings"]


# --- Environment proxy check (gateway worker only) -----------------------------
@pytest.fixture
def clean_proxy_env(monkeypatch):
    for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "NO_PROXY", "http_proxy", "https_proxy", "all_proxy", "no_proxy"):
        monkeypatch.delenv(name, raising=False)
    return monkeypatch


def test_proxy_in_environment_blocks_only_when_checked(clean_proxy_env):
    clean_proxy_env.setenv("HTTPS_PROXY", "http://proxy.invalid:3128")
    with FakeOllamaServer(models=["m"]) as srv:
        legacy = validate_runtime_security("ollama", srv.base_url)
        checked = validate_runtime_security("ollama", srv.base_url, check_proxy=True)
    assert legacy["safe_to_use"] is True and "proxy_in_environment" not in legacy["warnings"]
    assert checked["safe_to_use"] is False and "proxy_in_environment" in checked["warnings"]


def test_proxy_in_environment_passes_when_loopback_is_excluded(clean_proxy_env):
    clean_proxy_env.setenv("HTTPS_PROXY", "http://proxy.invalid:3128")
    clean_proxy_env.setenv("NO_PROXY", "127.0.0.1,::1")
    with FakeOllamaServer(models=["m"]) as srv:
        report = validate_runtime_security("ollama", srv.base_url, check_proxy=True)
    assert report["safe_to_use"] is True and "proxy_in_environment" not in report["warnings"]
