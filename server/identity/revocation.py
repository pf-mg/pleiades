"""``POST /v1/pleiades/key-revocations``: Rocket Web tells the Gateway that a user's key is no longer valid.

The caller sends ``Authorization: Bearer <service key>`` from an address in ``PLEIADES_ROCKET_WEB_ADDRESSES``
and the body ``{"user_id": "<uuid>"}``. The check is the one ``service_identity`` applies to the service key
(constant-time key comparison, origin in the allowed ranges). On acceptance every Key_Cache entry of that
user is dropped and the answer is 204. A wrong key or origin gives 403 ``forbidden_origin`` and changes
nothing; a malformed body gives 400 ``invalid_request``. A request already authenticated before the signal
is left to finish.

The route is served on the client listener only (see ``CLIENT_ROUTES`` in ``server/app.py``).
"""

from __future__ import annotations

import json
import logging
from typing import Any, Callable, Optional, Protocol, Sequence

from server.auth.custom_auth import IpNetwork, address_allowed, canonical_user_id, is_service_key

logger = logging.getLogger(__name__)

PATH = "/v1/pleiades/key-revocations"
MAX_BODY_BYTES = 1024


class RevocableCache(Protocol):
    def drop_user(self, user_id: str) -> int: ...


def _bearer(value: str) -> str:
    value = (value or "").strip()
    return value[7:].strip() if value.lower().startswith("bearer ") else value


def parse_user_id(body: bytes) -> Optional[str]:
    """The canonical user id in a ``{"user_id": ...}`` body, or ``None`` when the body is not that."""
    try:
        data = json.loads(body)
    except (ValueError, UnicodeDecodeError):
        return None
    if not isinstance(data, dict):
        return None
    value = data.get("user_id")
    return canonical_user_id(value) if isinstance(value, str) else None


class KeyRevocationMiddleware:
    def __init__(
        self,
        app: Any,
        cache: RevocableCache,
        service_key: str,
        allowed_addresses: Sequence[IpNetwork],
    ) -> None:
        self.app = app
        self.cache = cache
        self.service_key = service_key
        self.allowed_addresses = tuple(allowed_addresses)

    async def __call__(self, scope: dict, receive: Callable, send: Callable) -> None:
        if scope["type"] != "http" or scope.get("method") != "POST" or scope.get("path") != PATH:
            await self.app(scope, receive, send)
            return
        from starlette.requests import Request  # noqa: PLC0415
        from starlette.responses import Response  # noqa: PLC0415

        from server.errors import error_response  # noqa: PLC0415

        request = Request(scope, receive)
        response: Any
        try:
            client = scope.get("client")
            origin = client[0] if client else None
            key = _bearer(request.headers.get("authorization") or "")
            if not is_service_key(key, self.service_key) or not address_allowed(origin, self.allowed_addresses):
                response = error_response("forbidden_origin", "Origin not allowed.", chat=False)
            else:
                user_id = await self._read_user_id(request)
                if user_id is None:
                    response = error_response("invalid_request", "Body must be {\"user_id\": \"<uuid>\"}.", chat=False)
                else:
                    self.cache.drop_user(user_id)
                    response = Response(status_code=204, headers={"cache-control": "no-store"})
        except Exception:  # noqa: BLE001
            logger.exception("key revocation failed")
            response = error_response("internal_error", "Internal server error.", chat=False)
        await response(scope, receive, send)

    @staticmethod
    async def _read_user_id(request: Any) -> Optional[str]:
        chunks: list[bytes] = []
        size = 0
        async for chunk in request.stream():
            size += len(chunk)
            if size > MAX_BODY_BYTES:
                return None
            chunks.append(chunk)
        return parse_user_id(b"".join(chunks))
