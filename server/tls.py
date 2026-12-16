"""TLS policy of the gateway: verified clients, where clear text is allowed, and certificate expiry.

Every network connection of the platform is TLS (docs/architecture.md). Clear text stays possible only on
loopback and between containers of the same Docker network. This module holds the pure decisions; the start
checks in ``server/boot.py`` and the verified HTTP clients call it.
"""

from __future__ import annotations

import ipaddress
import ssl
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date, datetime, timezone
from pathlib import Path
from typing import Final
from urllib.parse import urlsplit

from cryptography import x509

WARN_DAYS: Final = 30

# Listener modes that are served over TLS. Anything else (``off``, ``false``, empty) is clear text.
_TLS_MODES: Final = frozenset({"files", "internal", "true", "acme"})


def client_context(bundle_path: str | Path) -> ssl.SSLContext:
    """Return a client context that trusts the system roots plus the Trust_Bundle, TLS 1.2 or newer."""
    context = ssl.create_default_context()
    context.load_verify_locations(cafile=str(bundle_path))
    context.minimum_version = ssl.TLSVersion.TLSv1_2
    return context


def _host_of(url_or_host: str) -> str:
    """Extract the host from a URL, ``host:port`` or a bare host (IPv6 with or without brackets)."""
    text = url_or_host.strip()
    if "://" not in text:
        try:
            ipaddress.ip_address(text.strip("[]"))
        except ValueError:
            text = "//" + text
        else:
            return text.strip("[]")
    try:
        host = urlsplit(text).hostname
    except ValueError:
        return ""
    return host or ""


def _is_loopback(host: str) -> bool:
    if host.lower() == "localhost":
        return True
    try:
        return ipaddress.ip_address(host.strip("[]")).is_loopback
    except ValueError:
        return False


def clear_text_allowed(url_or_host: str, service_names: Iterable[str] = ()) -> bool:
    """True only for ``localhost``, loopback addresses and the given Docker service names."""
    host = _host_of(url_or_host)
    if not host:
        return False
    if _is_loopback(host):
        return True
    return host.lower() in {name.lower() for name in service_names}


def listener_policy(bind: str, tls_modes: Mapping[str, str]) -> list[str]:
    """Names of the listeners that would serve clear text on a non-loopback bind address.

    ``tls_modes`` maps a listener name to its TLS mode (``files``, ``internal``, ``off``...). On a loopback
    bind nothing is reported (Development_Mode).
    """
    if _is_loopback(_host_of(bind)):
        return []
    return [name for name, mode in tls_modes.items() if str(mode).strip().lower() not in _TLS_MODES]


@dataclass(frozen=True)
class CertStatus:
    expires_at: datetime
    days_left: int
    warn: bool


def certificate_status(path: str | Path, now: datetime) -> CertStatus:
    """Expiry of the first certificate in a PEM file; ``warn`` when ``WARN_DAYS`` or fewer days remain."""
    certificate = x509.load_pem_x509_certificate(Path(path).read_bytes())
    expires_at = certificate.not_valid_after_utc
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    days_left = (expires_at - now).days
    return CertStatus(expires_at=expires_at, days_left=days_left, warn=days_left <= WARN_DAYS)


def should_log_expiry_warning(last_logged_date: date | None, now: datetime, status: CertStatus) -> bool:
    """Whether the expiry warning line is due: the status warns and none was written on ``now``'s calendar day.

    The caller stores ``now.date()`` as ``last_logged_date`` after writing the line, so at most one line is
    written per calendar day (UTC when ``now`` is naive).
    """
    if not status.warn:
        return False
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    return last_logged_date != now.date()
