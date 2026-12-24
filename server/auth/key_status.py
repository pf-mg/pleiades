"""Personal key validation against the Rocket Web key-status endpoint.

``KeyStatusClient.validate`` maps the endpoint answer to an ``Identity`` or raises
``AuthError`` with one of the Pleiades codes:

* 200 with role ``user`` or ``admin``: identity with the e-mail received.
* 200 with role ``pending``: ``account_pending`` (403).
* 401: ``invalid_token`` (401).
* timeout, network error, 5xx, any other status or an invalid body:
  ``identity_unavailable`` (503).

``KeyCache`` keeps only ``sha256(key)`` and expires entries after
``PLEIADES_KEY_CACHE_SECONDS``. Only successful identities are cached.
"""

from __future__ import annotations

import hashlib
import logging
import os
import ssl
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Mapping, Optional

import httpx

from server.tls import client_context

logger = logging.getLogger(__name__)

DEFAULT_TRUST_BUNDLE = "/etc/rocket-platform/tls/trust-bundle.pem"


def trust_bundle_verify(env: Optional[Mapping[str, str]] = None) -> ssl.SSLContext | bool:
    """``verify`` argument for the outgoing httpx clients: system roots plus ``PLEIADES_TRUST_BUNDLE``.

    When the bundle file does not exist (Development_Mode, no TLS_Directory), only the system roots apply.
    """
    env = os.environ if env is None else env
    path = (env.get("PLEIADES_TRUST_BUNDLE") or "").strip() or DEFAULT_TRUST_BUNDLE
    if not Path(path).is_file():
        return True
    return client_context(path)


def verification_failure(error: BaseException) -> Optional[str]:
    """The reason of a certificate verification failure found in the cause chain of ``error``, else ``None``."""
    seen: set[int] = set()
    current: Optional[BaseException] = error
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        if isinstance(current, ssl.SSLCertVerificationError):
            return current.verify_message or "certificate verification failed"
        current = current.__cause__ or current.__context__
    return None


def log_verification_failure(error: BaseException, url: str) -> None:
    """Log a failed certificate verification with host and reason only, never request content."""
    reason = verification_failure(error)
    if reason is not None:
        logger.warning("tls verification failed host=%s reason=%s", httpx.URL(url).host, reason)


KEY_STATUS_PATH = "/api/v1/rocket/key-status"
DEFAULT_TIMEOUT_SECONDS = 5.0
DEFAULT_CACHE_SECONDS = 30
DEFAULT_CACHE_MAX_ENTRIES = 4096

ROLE_USER = "user"
ROLE_ADMIN = "admin"
ROLE_PENDING = "pending"

INVALID_TOKEN = "invalid_token"
ACCOUNT_PENDING = "account_pending"
IDENTITY_UNAVAILABLE = "identity_unavailable"
FORBIDDEN_ORIGIN = "forbidden_origin"

_STATUS = {INVALID_TOKEN: 401, ACCOUNT_PENDING: 403, IDENTITY_UNAVAILABLE: 503, FORBIDDEN_ORIGIN: 403}
_MESSAGES = {
    INVALID_TOKEN: "Invalid API key.",
    ACCOUNT_PENDING: "Account pending approval.",
    IDENTITY_UNAVAILABLE: "Identity service unavailable.",
    FORBIDDEN_ORIGIN: "Request origin not allowed.",
}


class AuthError(Exception):
    """Authentication failure. ``code`` is a key of ``server.errors.ERROR_TABLE``."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code

    @property
    def status_code(self) -> int:
        return _STATUS[self.code]

    @property
    def message(self) -> str:
        return _MESSAGES[self.code]


@dataclass(frozen=True)
class Identity:
    email: str
    role: str = ROLE_USER
    user_id: Optional[str] = None
    name: Optional[str] = None
    key_created_at: Optional[datetime] = None
    key_expires_at: Optional[datetime] = None
    key_last_used_at: Optional[datetime] = None


def hash_key(key: str) -> str:
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


def cache_seconds_from_env(env: Optional[Mapping[str, str]] = None) -> float:
    env = os.environ if env is None else env
    raw = env.get("PLEIADES_KEY_CACHE_SECONDS")
    if raw is None or raw.strip() == "":
        return float(DEFAULT_CACHE_SECONDS)
    try:
        value = float(raw)
    except ValueError:
        return float(DEFAULT_CACHE_SECONDS)
    return value if value >= 0 else float(DEFAULT_CACHE_SECONDS)


def effective_ttl(configured_seconds: float, expires_at: Optional[datetime], now: datetime) -> float:
    """Cache TTL bounded by the key's remaining lifetime; never negative.

    ``expires_at`` unset: the configured TTL. A naive ``expires_at`` or ``now`` is taken as UTC.
    """
    configured = max(0.0, float(configured_seconds))
    if expires_at is None:
        return configured
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    if now.tzinfo is None:
        now = now.replace(tzinfo=timezone.utc)
    return min(configured, max(0.0, (expires_at - now).total_seconds()))
class KeyCache:
    """Identity cache keyed by ``sha256(key)``. The plain key is never stored.

    A reverse index ``user_id -> digests`` makes ``drop_user`` cost proportional to the entries of
    that user, not to the size of the cache.
    """

    def __init__(
        self,
        ttl_seconds: float = DEFAULT_CACHE_SECONDS,
        *,
        max_entries: int = DEFAULT_CACHE_MAX_ENTRIES,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._ttl = float(ttl_seconds)
        self._max = max(1, int(max_entries))
        self._clock = clock
        self._entries: dict[str, tuple[Identity, float]] = {}
        self._by_user: dict[str, set[str]] = {}

    def __len__(self) -> int:
        return len(self._entries)

    @property
    def ttl_seconds(self) -> float:
        return self._ttl

    def _remove(self, digest: str) -> None:
        entry = self._entries.pop(digest, None)
        if entry is None:
            return
        user_id = entry[0].user_id
        if user_id is not None:
            digests = self._by_user.get(user_id)
            if digests is not None:
                digests.discard(digest)
                if not digests:
                    del self._by_user[user_id]

    def get(self, key: str) -> Optional[Identity]:
        digest = hash_key(key)
        entry = self._entries.get(digest)
        if entry is None:
            return None
        identity, expires_at = entry
        if self._clock() >= expires_at:
            self._remove(digest)
            return None
        return identity

    def put(self, key: str, identity: Identity, ttl_override: Optional[float] = None) -> None:
        """Cache ``identity``. ``ttl_override`` replaces the configured TTL (never raises it above it)."""
        ttl = self._ttl if ttl_override is None else min(self._ttl, float(ttl_override))
        if ttl <= 0:
            return
        now = self._clock()
        digest = hash_key(key)
        self._remove(digest)
        if len(self._entries) >= self._max:
            for stale in [d for d, e in self._entries.items() if e[1] <= now]:
                self._remove(stale)
            while len(self._entries) >= self._max:
                self._remove(next(iter(self._entries)))
        self._entries[digest] = (identity, now + ttl)
        if identity.user_id is not None:
            self._by_user.setdefault(identity.user_id, set()).add(digest)

    def drop_user(self, user_id: str) -> int:
        """Remove every entry of ``user_id``; return how many were removed."""
        digests = self._by_user.pop(user_id, None)
        if not digests:
            return 0
        for digest in digests:
            self._entries.pop(digest, None)
        return len(digests)

    def clear(self) -> None:
        self._entries.clear()
        self._by_user.clear()

class KeyStatusClient:
    """Validates a personal key at the Rocket Web ``key-status`` endpoint."""

    def __init__(
        self,
        base_url: str,
        *,
        cache: Optional[KeyCache] = None,
        timeout: float = DEFAULT_TIMEOUT_SECONDS,
        transport: Optional[httpx.AsyncBaseTransport] = None,
    ) -> None:
        self._url = base_url.rstrip("/") + KEY_STATUS_PATH
        self._cache = cache
        # With an injected transport (tests) no TLS happens, so ``verify`` only matters on the real transport.
        self._http = httpx.AsyncClient(
            timeout=timeout,
            transport=transport,
            follow_redirects=False,
            trust_env=False,
            verify=True if transport is not None else trust_bundle_verify(),
        )

    async def aclose(self) -> None:
        await self._http.aclose()

    async def validate(self, key: str) -> Identity:
        identity, _ = await self.validate_with_source(key)
        return identity

    async def validate_with_source(self, key: str) -> tuple[Identity, bool]:
        """The identity of ``key`` and whether Rocket Web reported it now (``False`` for a Key_Cache hit)."""
        if not key:
            raise AuthError(INVALID_TOKEN)
        if self._cache is not None:
            cached = self._cache.get(key)
            if cached is not None:
                return cached, False
        try:
            response = await self._http.get(self._url, headers={"Authorization": f"Bearer {key}"})
        except httpx.HTTPError as error:
            log_verification_failure(error, self._url)
            raise AuthError(IDENTITY_UNAVAILABLE) from None
        identity = _map_response(response)
        if self._cache is not None:
            ttl = effective_ttl(self._cache.ttl_seconds, identity.key_expires_at, datetime.now(timezone.utc))
            self._cache.put(key, identity, ttl_override=ttl)
        return identity, True


def _map_response(response: httpx.Response) -> Identity:
    status = response.status_code
    if status == 401:
        raise AuthError(INVALID_TOKEN)
    if status != 200:
        raise AuthError(IDENTITY_UNAVAILABLE)
    try:
        body = response.json()
    except ValueError:
        raise AuthError(IDENTITY_UNAVAILABLE) from None
    if not isinstance(body, dict):
        raise AuthError(IDENTITY_UNAVAILABLE)
    role = body.get("role")
    if role == ROLE_PENDING:
        raise AuthError(ACCOUNT_PENDING)
    email = body.get("email")
    if role not in (ROLE_USER, ROLE_ADMIN) or not isinstance(email, str) or not email.strip():
        raise AuthError(IDENTITY_UNAVAILABLE)
    # Imported here: custom_auth imports this module at load time.
    from server.auth.custom_auth import canonical_user_id

    raw_id = body.get("id")
    user_id = canonical_user_id(raw_id) if isinstance(raw_id, str) else None
    if user_id is None:
        raise AuthError(IDENTITY_UNAVAILABLE)
    name = body.get("name")
    key = body.get("key")
    key = key if isinstance(key, dict) else {}
    return Identity(
        email=email,
        role=role,
        user_id=user_id,
        name=name if isinstance(name, str) else None,
        key_created_at=_parse_datetime(key.get("created_at")),
        key_expires_at=_parse_datetime(key.get("expires_at")),
        key_last_used_at=_parse_datetime(key.get("last_used_at")),
    )


def _parse_datetime(value: object) -> Optional[datetime]:
    """Unix seconds (Requirement 8.7) or ISO-8601 string to an aware ``datetime``; anything else is ``None``."""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        try:
            return datetime.fromtimestamp(value, tz=timezone.utc)
        except (OverflowError, OSError, ValueError):
            return None
    if not isinstance(value, str) or not value.strip():
        return None
    text = value.strip()
    if text[-1] in "zZ":
        text = text[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(text)
    except ValueError:
        return None
    return parsed if parsed.tzinfo is not None else parsed.replace(tzinfo=timezone.utc)
