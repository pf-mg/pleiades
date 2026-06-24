from urllib.parse import urlparse
import httpx
import psutil


ALLOWED_HOSTS = {"127.0.0.1", "::1"}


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
    try:
        for conn in psutil.net_connections(kind="inet"):
            if not conn.laddr or conn.laddr.port != port or conn.status != psutil.CONN_LISTEN:
                continue
            host = conn.laddr.ip
            if host not in ALLOWED_HOSTS:
                loopback_only = False
            pid = conn.pid
            if pid:
                proc = psutil.Process(pid)
                process_name = proc.name()
    except Exception as exc:
        warnings.append(f"process_check_unavailable:{type(exc).__name__}")
    return loopback_only, process_name, pid, warnings


def validate_ollama_security(url: str, timeout: int = 5) -> dict:
    report = validate_ollama_url(url)
    parsed = urlparse(url)
    if not report["host_allowed"]:
        report["warnings"].append("ollama_host_not_allowed")
        return report
    loopback_only, process_name, pid, warnings = _listener_report(parsed.port or 11434)
    report["loopback_only"] = loopback_only
    report["process_name"] = process_name
    report["pid"] = pid
    report["process_valid"] = process_name in {"ollama", "ollama.exe"} if process_name else False
    report["warnings"].extend(warnings)
    if not loopback_only:
        report["warnings"].append("ollama_exposed_outside_loopback")
    try:
        with httpx.Client(timeout=timeout, trust_env=False) as client:
            res = client.get(f"{url.rstrip('/')}/api/tags")
        report["tags_endpoint_valid"] = res.status_code == 200 and isinstance(res.json().get("models", []), list)
    except Exception as exc:
        report["warnings"].append(f"tags_check_failed:{type(exc).__name__}")
    report["safe_to_use"] = bool(report["host_allowed"] and report["loopback_only"] and report["tags_endpoint_valid"])
    return report
