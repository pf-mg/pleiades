"""``doctor``: checks the GPU, the runtimes, the certificate trust and the Gateway, and prints a redacted report.

Requirement 11.5: the output never holds a Worker_Token, a registration code, a key, the host name of the server or a
path with the name of the user. ``redact`` is applied to every line before it is printed.
"""
from __future__ import annotations

import os
import re
import shutil
import socket
import ssl
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Iterable, Optional
from urllib.parse import urlsplit

import httpx

from . import state, tls
from .procflags import NO_WINDOW

OK, WARN, FAIL = "ok", "warn", "fail"
REDACTED = "[redacted]"
MAX_DETAIL = 300

_SECRET_PATTERNS = (
    re.compile(r"pld_[A-Za-z0-9]+_[A-Za-z0-9_\-]+"),  # Worker_Token, registration code, API key of the platform
    re.compile(r"(?i)\b(bearer|basic)\s+[A-Za-z0-9._~+/=\-]{6,}"),
    re.compile(r"\bsk-[A-Za-z0-9_\-]{8,}"),
    re.compile(r"(?i)\b(authorization|api[_-]?key|token|secret|password|code)(\s*[=:]\s*)[^\s,;'\"]+"),
)
_EMAIL = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
_URL_HOST = re.compile(r"(?i)\b([a-z][a-z0-9+.\-]*://)(?:[^/\s:@]+(?::[^/\s@]*)?@)?(\[[0-9a-f:]+\]|[^/\s:?#]+)")


def _loopback(host: str) -> bool:
    return tls.is_loopback_host(host)


def redact(text: str, hosts: Iterable[str] = (), extra: Iterable[str] = ()) -> str:
    """Remove secrets, e-mail addresses, remote host names and user names from ``text``.

    ``hosts`` are host names to hide even when they appear without a scheme; ``extra`` are literal values to hide.
    """
    out = str(text)
    for value in sorted({v for v in extra if v and len(v) >= 4}, key=len, reverse=True):
        out = out.replace(value, REDACTED)
    for pattern in _SECRET_PATTERNS[:3]:
        out = pattern.sub(REDACTED, out)
    out = _SECRET_PATTERNS[3].sub(lambda m: f"{m.group(1)}{m.group(2)}{REDACTED}", out)
    out = _EMAIL.sub(REDACTED, out)
    out = _URL_HOST.sub(lambda m: m.group(0) if _loopback(m.group(2).strip("[]")) else f"{m.group(1)}<host>", out)
    for host in sorted({h for h in hosts if h and not _loopback(h)}, key=len, reverse=True):
        out = re.sub(re.escape(host), "<host>", out, flags=re.IGNORECASE)
    out = _hide_user_paths(out)
    return out


def _hide_user_paths(text: str) -> str:
    home = str(Path.home())
    if home and home not in ("/", "\\"):
        for variant in {home, home.replace("\\", "/")}:
            text = text.replace(variant, "~")
    text = re.sub(r"(?i)([A-Z]:[\\/]+Users[\\/]+)[^\\/\s]+", r"\1<user>", text)
    text = re.sub(r"(/(?:home|Users)/)[^/\s]+", r"\1<user>", text)
    user = os.environ.get("USERNAME") or os.environ.get("USER") or ""
    if len(user) >= 3:
        text = re.sub(rf"(?<![A-Za-z0-9]){re.escape(user)}(?![A-Za-z0-9])", "<user>", text)
    return text


@dataclass
class Check:
    name: str
    status: str
    detail: str = ""

    def line(self) -> str:
        mark = {OK: "ok  ", WARN: "warn", FAIL: "FAIL"}[self.status]
        return f"[{mark}] {self.name}" + (f": {self.detail}" if self.detail else "")


# -- checks ------------------------------------------------------------------------------


def _run(command: list[str]) -> Optional[str]:
    try:
        res = subprocess.run(
            command, capture_output=True, text=True, timeout=10, check=False, stdin=subprocess.DEVNULL, creationflags=NO_WINDOW
        )
    except (OSError, subprocess.SubprocessError):
        return None
    return res.stdout if res.returncode == 0 else None


def check_gpu() -> list[Check]:
    exe = shutil.which("nvidia-smi")
    if not exe:
        return [Check("GPU", WARN, "nvidia-smi not found: no NVIDIA GPU or driver")]
    out = _run([exe, "--query-gpu=name,driver_version,memory.total", "--format=csv,noheader,nounits"])
    if not out or not out.strip():
        return [Check("GPU", FAIL, "nvidia-smi did not answer")]
    checks = []
    for index, line in enumerate(out.strip().splitlines()):
        parts = [p.strip() for p in line.split(",")]
        if len(parts) == 3:
            checks.append(Check(f"GPU {index}", OK, f"{parts[0]}, driver {parts[1]}, {parts[2]} MiB"))
    cuda = re.search(r"CUDA Version:\s*([\d.]+)", _run([exe]) or "")
    checks.append(Check("CUDA", OK if cuda else WARN, f"driver supports CUDA {cuda.group(1)}" if cuda else "version not reported"))
    return checks or [Check("GPU", WARN, "unexpected nvidia-smi output")]


_PROBES = {"ollama": "/api/tags", "vllm": "/v1/models"}


def check_runtimes(urls: dict[str, str], get: Optional[Callable[..., Any]] = None) -> list[Check]:
    """Each runtime answers on its loopback URL. A runtime that is not running is a warning: another one may be in use."""
    get = get or httpx.get
    checks = []
    for name, url in urls.items():
        try:
            res = get(url.rstrip("/") + _PROBES.get(name, "/"), timeout=3, follow_redirects=False)
        except httpx.HTTPError as exc:
            checks.append(Check(f"Runtime {name}", WARN, f"not reachable ({type(exc).__name__})"))
            continue
        status = OK if res.status_code == 200 else WARN
        checks.append(Check(f"Runtime {name}", status, f"HTTP {res.status_code}"))
    return checks


def check_trust() -> Check:
    path = tls.trust_bundle_path()
    if not path.is_file():
        return Check("Platform_CA trust", WARN, "no trust bundle in the state folder; only the system roots are trusted")
    try:
        tls.client_context(path)
    except (ssl.SSLError, OSError) as exc:
        return Check("Platform_CA trust", FAIL, f"the trust bundle cannot be loaded ({type(exc).__name__})")
    return Check("Platform_CA trust", OK, "trust bundle loads")


def check_gateway(server_url: str, get: Optional[Callable[..., Any]] = None) -> list[Check]:
    """A TLS handshake with the verified context, then an unauthenticated request. No token is sent."""
    if not server_url:
        return [Check("Gateway", FAIL, "no server URL: run `register` first")]
    try:
        tls.check_server_url(server_url)
    except tls.InsecureServerUrlError as exc:
        return [Check("Gateway URL", FAIL, str(exc))]
    parts = urlsplit(server_url)
    checks: list[Check] = []
    if parts.scheme.lower() in ("https", "wss") and parts.hostname:
        try:
            with socket.create_connection((parts.hostname, parts.port or 443), timeout=5) as raw:
                with tls.client_context().wrap_socket(raw, server_hostname=parts.hostname) as conn:
                    checks.append(Check("TLS handshake", OK, conn.version() or ""))
        except ssl.SSLCertVerificationError:
            return [Check("TLS handshake", FAIL, "the certificate is not trusted (check the trust bundle)")]
        except (OSError, ssl.SSLError) as exc:
            return [Check("TLS handshake", FAIL, f"failed ({type(exc).__name__})")]
    get = get or httpx.get
    try:
        res = get(server_url, timeout=5, verify=tls.context_for(server_url) or True, follow_redirects=False)
        checks.append(Check("Gateway reachable", OK, f"HTTP {res.status_code}"))
    except httpx.HTTPError as exc:
        checks.append(Check("Gateway reachable", FAIL, f"failed ({type(exc).__name__})"))
    return checks


def check_state_dir() -> Check:
    folder = state.state_dir()
    if not folder.is_dir():
        return Check("State folder", WARN, f"{folder} does not exist yet")
    if os.name == "nt":
        return Check("State folder", OK if os.access(folder, os.W_OK) else FAIL, f"{folder} (access limited by the ACL set at creation)")
    mode = folder.stat().st_mode & 0o777
    if mode & 0o077:
        return Check("State folder", FAIL, f"{folder} has mode {mode:03o}; expected 700")
    return Check("State folder", OK, f"{folder} has mode {mode:03o}")


def install_mode() -> Check:
    from .auto_update import INSTALL_MODE_ENV

    value = os.environ.get(INSTALL_MODE_ENV, "")
    if value == "user":
        return Check("Install mode", OK, "user (per-user service)")
    if value:
        return Check("Install mode", OK, value)
    return Check("Install mode", OK, "system service or manual run (no install mode set)")


def run_checks(config: dict[str, Any], urls: dict[str, str]) -> list[Check]:
    checks = [Check("Platform", OK, f"{sys.platform}, Python {sys.version_info.major}.{sys.version_info.minor}")]
    checks.append(install_mode())
    checks.append(check_state_dir())
    checks.append(Check("Registration", OK if state.load_token() else WARN, "token stored" if state.load_token() else "not registered"))
    checks.extend(check_gpu())
    checks.extend(check_runtimes(urls))
    checks.append(check_trust())
    checks.extend(check_gateway(str(config.get("server_url") or "")))
    return checks


def build_report(checks: list[Check], config: dict[str, Any]) -> list[str]:
    """Report lines with every secret, the server host and the user name removed."""
    host = urlsplit(str(config.get("server_url") or "")).hostname or ""
    extra = [state.load_token() or "", str(config.get("owner_email") or ""), str(config.get("name") or "")]
    hosts = [host, socket.gethostname()]
    return [redact(c.line(), hosts, extra)[:MAX_DETAIL] for c in checks]


def run(config: dict[str, Any], urls: dict[str, str]) -> int:
    """Print the report. Exit code 1 when a check failed."""
    checks = run_checks(config, urls)
    for line in build_report(checks, config):
        print(line)
    return 1 if any(c.status == FAIL for c in checks) else 0
