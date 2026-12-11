import os
from urllib.parse import urlparse
from urllib.request import proxy_bypass_environment

import httpx
import psutil


ALLOWED_HOSTS = {"127.0.0.1", "::1"}

DEFAULT_PORTS = {"ollama": 11434, "vllm": 8001}
PROCESS_NAMES = {"ollama": {"ollama", "ollama.exe"}}


def validate_ollama_url(url: str) -> dict:
    parsed = urlparse(url)
    host = parsed.hostname
    return {
        "ollama_url": url,
        "host_allowed": host in ALLOWED_HOSTS,
        "loopback_only": host in ALLOWED_HOSTS,
        "process_check_supported": True,
        "process_name": None,
        "process_valid": False,
        "tags_endpoint_valid": False,
        "safe_to_use": False,
        "warnings": [],
    }


def _listener_report(port: int) -> tuple[bool, str | None, int | None, list[str]]:
    warnings = []
    process_name = None
    pid = None
    loopback_only = True
    found = False
    try:
        for conn in psutil.net_connections(kind="inet"):
            if not conn.laddr or conn.laddr.port != port or conn.status != psutil.CONN_LISTEN:
                continue
            found = True
            host = conn.laddr.ip
            if host not in ALLOWED_HOSTS:
                loopback_only = False
            pid = conn.pid
            if pid:
                proc = psutil.Process(pid)
                process_name = proc.name()
    except Exception as exc:
        warnings.append(f"process_check_unavailable:{type(exc).__name__}")
    else:
        if not found or (pid is None):
            # Listener not visible (e.g. runtime in Docker or WSL2) or owner unknown.
            warnings.append("process_check_unavailable")
    return loopback_only, process_name, pid, warnings


def _runtime_name(adapter) -> str:
    return adapter if isinstance(adapter, str) else getattr(adapter, "name", "")


def _probe_endpoint(runtime: str, url: str, api_key_header: dict, timeout: int) -> tuple[bool, list[str]]:
    """Probe the model listing endpoint with trust_env disabled. Never records the key."""
    path = "/api/tags" if runtime == "ollama" else "/v1/models"
    key = "models" if runtime == "ollama" else "data"
    try:
        with httpx.Client(timeout=timeout, trust_env=False) as client:
            res = client.get(f"{url.rstrip('/')}{path}", headers=api_key_header)
        if res.status_code in (401, 403):
            return False, [f"{runtime}_auth_failed"]
        valid = res.status_code == 200 and isinstance(res.json().get(key, []), list)
        return valid, []
    except Exception as exc:
        return False, [f"{'tags' if runtime == 'ollama' else 'models'}_check_failed:{type(exc).__name__}"]


PROXY_VARIABLES = ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY")


def environment_proxy_applies(host: str | None) -> bool:
    """True when the environment names a proxy that would carry traffic to ``host``.

    ``NO_PROXY`` entries that cover the host are honoured, so a machine behind a corporate proxy passes once the
    loopback is excluded.
    """
    if not host or not any(os.environ.get(name, "").strip() for name in PROXY_VARIABLES):
        return False
    return not proxy_bypass_environment(host)


def validate_runtime_security(adapter, url: str, timeout: int = 5, strict: bool = False, check_proxy: bool = False) -> dict:
    """Security report for one local runtime (`adapter` is a LocalRuntime or its name).

    Checks: loopback-only host, loopback-only listener on the port, no environment
    proxy (trust_env disabled). For vLLM without an API key the warning
    `vllm_no_api_key` is added; the runtime stays usable in warn-only mode and is
    blocked when `strict` is true. The API key is never put in the report.
    """
    runtime = _runtime_name(adapter)
    parsed = urlparse(url)
    host = parsed.hostname
    host_allowed = host in ALLOWED_HOSTS
    report = {
        "runtime": runtime,
        "url": url,
        "host_allowed": host_allowed,
        "loopback_only": host_allowed,
        "process_check_supported": True,
        "process_name": None,
        "process_valid": False,
        "endpoint_valid": False,
        "safe_to_use": False,
        "warnings": [],
    }
    if not host_allowed:
        report["warnings"].append(f"{runtime}_host_not_allowed")
        return report

    loopback_only, process_name, pid, warnings = _listener_report(parsed.port or DEFAULT_PORTS.get(runtime, 80))
    report["loopback_only"] = loopback_only
    report["process_name"] = process_name
    report["pid"] = pid
    names = PROCESS_NAMES.get(runtime)
    report["process_valid"] = bool(process_name and (names is None or process_name in names))
    report["warnings"].extend(warnings)
    if not loopback_only:
        report["warnings"].append(f"{runtime}_exposed_outside_loopback")

    has_key = bool(getattr(adapter, "has_api_key", False))
    headers = {}
    if has_key:
        headers = getattr(adapter, "_headers", lambda: {})()
    proxy_blocked = False
    if check_proxy and environment_proxy_applies(host):
        report["warnings"].append("proxy_in_environment")
        proxy_blocked = True
    report["endpoint_valid"], probe_warnings = _probe_endpoint(runtime, url, headers, timeout)
    report["warnings"].extend(probe_warnings)

    blocked_by_key = False
    if runtime == "vllm" and not has_key and report["endpoint_valid"]:
        report["warnings"].append("vllm_no_api_key")
        blocked_by_key = strict
    report["safe_to_use"] = bool(
        report["host_allowed"] and report["loopback_only"] and report["endpoint_valid"] and not blocked_by_key and not proxy_blocked
    )
    return report


def validate_ollama_security(url: str, timeout: int = 5) -> dict:
    """Thin wrapper kept for existing callers; returns the legacy Ollama report shape."""
    generic = validate_runtime_security("ollama", url, timeout=timeout)
    report = validate_ollama_url(url)
    report.update(
        {
            "host_allowed": generic["host_allowed"],
            "loopback_only": generic["loopback_only"],
            "process_name": generic["process_name"],
            "process_valid": generic["process_valid"],
            "tags_endpoint_valid": generic["endpoint_valid"],
            "safe_to_use": generic["safe_to_use"],
            "warnings": generic["warnings"],
        }
    )
    if "pid" in generic:
        report["pid"] = generic["pid"]
    return report
