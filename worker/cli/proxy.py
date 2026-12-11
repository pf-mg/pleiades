"""Corporate proxy support: the proxy carries only the connection to the Pleiades server.

The proxy comes from the usual environment variables (``HTTPS_PROXY``, ``HTTP_PROXY``, in either case, and the
system settings on Windows). The local runtime is never reached through it: every HTTP client that talks to a
runtime is built with ``trust_env=False``, and ``force_loopback_no_proxy`` adds the loopback addresses to
``NO_PROXY`` so that the runtime security check and any library that reads the environment agree.
"""
from __future__ import annotations

import logging
import os
from urllib.parse import urlsplit
from urllib.request import getproxies, proxy_bypass_environment

logger = logging.getLogger("pleiades.worker")

LOOPBACK_HOSTS = ("localhost", "127.0.0.1", "::1")
SUPPORTED_SCHEMES = ("http", "https")


def force_loopback_no_proxy() -> str:
    """Make sure ``NO_PROXY`` and ``no_proxy`` cover the loopback. Existing entries are kept. Returns the value."""
    current = [item.strip() for item in (os.environ.get("NO_PROXY") or os.environ.get("no_proxy") or "").split(",")]
    entries = [item for item in current if item]
    known = {item.lower() for item in entries}
    entries.extend(host for host in LOOPBACK_HOSTS if host not in known)
    value = ",".join(entries)
    os.environ["NO_PROXY"] = value
    os.environ["no_proxy"] = value
    return value


def server_proxy_url(server_url: str) -> str | None:
    """The proxy to use for the server at ``server_url``, or None for a direct connection.

    ``https`` and ``wss`` servers use ``HTTPS_PROXY``; ``http`` and ``ws`` servers use ``HTTP_PROXY``.
    ``NO_PROXY`` entries that cover the server host are honoured. Only ``http://`` and ``https://`` proxies are
    supported; anything else is ignored with a warning (the warning never includes the proxy address, which may
    carry credentials).
    """
    parts = urlsplit(server_url.strip())
    host = parts.hostname
    if not host:
        return None
    secure = parts.scheme in ("https", "wss")
    proxies = getproxies()
    proxy = proxies.get("https" if secure else "http")
    if not proxy or proxy_bypass_environment(host, proxies):
        return None
    if urlsplit(proxy).scheme not in SUPPORTED_SCHEMES:
        logger.warning("the proxy scheme is not supported; connecting to the server directly")
        return None
    return proxy
