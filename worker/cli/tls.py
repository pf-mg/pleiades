"""TLS policy of the worker: https/wss only (loopback excepted) and verification against the Trust_Bundle.

The Installer saves the Trust_Bundle as ``trust-bundle.pem`` in the state folder. The worker trusts the system
roots plus that file. The helpers here mirror ``server/tls.py``, because the worker package is installed
without the server package.
"""
from __future__ import annotations

import ipaddress
import os
import ssl
from pathlib import Path
from urllib.parse import urlsplit

from . import state

TRUST_BUNDLE_FILE = "trust-bundle.pem"
SERVER_URL_SETTING = "server_url (PLEIADES_SERVER_URL)"
DEFAULT_TLS_FAILURES = 5
TLS_FAILURE_WAIT_SECONDS = 600.0


class InsecureServerUrlError(Exception):
    """The configured server URL would send the worker token in clear text."""


def is_loopback_host(host: str) -> bool:
    if host.lower() == "localhost":
        return True
    try:
        return ipaddress.ip_address(host.strip("[]")).is_loopback
    except ValueError:
        return False


def check_server_url(server_url: str, setting: str = SERVER_URL_SETTING) -> None:
    """Accept ``https``/``wss``, and ``http``/``ws`` only on loopback. Raise ``InsecureServerUrlError`` otherwise."""
    try:
        parts = urlsplit(server_url.strip())
        host = parts.hostname or ""
    except ValueError:
        raise InsecureServerUrlError(f"the setting {setting} is not a valid URL.") from None
    scheme = parts.scheme.lower()
    if scheme in ("https", "wss") and host:
        return
    if scheme in ("http", "ws") and host and is_loopback_host(host):
        return
    if scheme in ("http", "ws") and host:
        raise InsecureServerUrlError(
            f"the setting {setting} uses clear text ({scheme}://) to a non-loopback host. Use an https:// URL."
        )
    raise InsecureServerUrlError(f"the setting {setting} must be an https:// URL (http:// only for localhost).")


def trust_bundle_path() -> Path:
    return state.state_dir() / TRUST_BUNDLE_FILE


def client_context(bundle_path: str | Path | None = None) -> ssl.SSLContext:
    """System roots plus the Trust_Bundle (when the file exists), TLS 1.2 or newer, certificate and host verified."""
    context = ssl.create_default_context()
    path = Path(bundle_path) if bundle_path is not None else trust_bundle_path()
    if path.is_file():
        context.load_verify_locations(cafile=str(path))
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    return context


def context_for(server_url: str) -> ssl.SSLContext | None:
    """The verified context for a TLS URL, ``None`` for a loopback clear-text URL."""
    return client_context() if urlsplit(server_url.strip()).scheme.lower() in ("https", "wss") else None


def tls_failure_limit() -> int:
    """``PLEIADES_TLS_FAILURES``: consecutive certificate failures before the long wait (default 5)."""
    try:
        value = int(os.environ.get("PLEIADES_TLS_FAILURES", ""))
    except ValueError:
        return DEFAULT_TLS_FAILURES
    return value if value > 0 else DEFAULT_TLS_FAILURES


def certificate_error(exc: BaseException) -> ssl.SSLCertVerificationError | None:
    """The certificate verification error inside ``exc`` (or its causes), if any."""
    seen: set[int] = set()
    current: BaseException | None = exc
    while current is not None and id(current) not in seen:
        if isinstance(current, ssl.SSLCertVerificationError):
            return current
        seen.add(id(current))
        current = current.__cause__ or current.__context__
    return None
