"""Gateway ``custom_auth``: Rocket Web service key and personal keys.

Configured as ``general_settings.custom_auth: server.auth.custom_auth.custom_auth`` with
``custom_auth_run_common_checks: true``.

* Client listener, key equal to ``PLEIADES_ROCKET_WEB_SERVICE_KEY`` (constant-time
  comparison): the request must come from an address in ``PLEIADES_ROCKET_WEB_ADDRESSES``
  and carry the user e-mail header and a canonical-UUID user id header. The user is that User_Id; the e-mail is a
  label. Otherwise 403 ``forbidden_origin``.
* Client listener, any other key: personal key, validated at the Rocket Web key-status
  endpoint (``PLEIADES_ROCKET_WEB_URL``) through ``KeyStatusClient``.
* Admin listener: handed to ``admin_delegate`` (master key and virtual keys, which
  include the dashboard session). The service key is never accepted there.
* Worker listener: no ``custom_auth`` (worker routes use the worker token).

The class does not import the gateway, so it can be tested alone.
"""

from __future__ import annotations

import hmac
import ipaddress
import os
import re
from dataclasses import dataclass
from typing import Any, Awaitable, Callable, Mapping, Optional, Sequence, Union

from server.auth.key_status import (
    FORBIDDEN_ORIGIN,
    IDENTITY_UNAVAILABLE,
    INVALID_TOKEN,
    AuthError,
    Identity,
    KeyCache,
    KeyStatusClient,
    cache_seconds_from_env,
)
from server.config import ADMIN, CLIENT, GatewayConfig

EMAIL_HEADER = "x-openwebui-user-email"
USER_ID_HEADER = "x-openwebui-user-id"
USER_ROLE = "internal_user"

IpNetwork = Union[ipaddress.IPv4Network, ipaddress.IPv6Network]
AdminDelegate = Callable[[Any, str], Awaitable[Any]]
TokenFactory = Callable[[Identity], Any]


def _normalize_ip(value: str) -> Optional[Union[ipaddress.IPv4Address, ipaddress.IPv6Address]]:
    try:
        address = ipaddress.ip_address(value.strip())
    except ValueError:
        return None
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped is not None:
        return address.ipv4_mapped
    return address


_MAPPED_PREFIX = ipaddress.IPv6Network("::ffff:0:0/96")


def fold_mapped_network(network: IpNetwork) -> IpNetwork:
    """A range inside the IPv4-mapped block becomes the IPv4 range it stands for.

    Origin addresses are normalized the same way, so a mapped range written in the
    configuration still matches.
    """
    if isinstance(network, ipaddress.IPv6Network) and network.prefixlen >= 96 and network.subnet_of(_MAPPED_PREFIX):
        mapped = ipaddress.IPv4Address(int(network.network_address) & 0xFFFFFFFF)
        return ipaddress.IPv4Network((mapped, network.prefixlen - 96))
    return network


def parse_addresses(raw: Optional[str]) -> tuple[IpNetwork, ...]:
    """Comma-separated IPs and CIDR ranges. An invalid entry raises ``ValueError``."""
    if raw is None:
        return ()
    return tuple(
        fold_mapped_network(ipaddress.ip_network(item.strip(), strict=False)) for item in raw.split(",") if item.strip()
    )


def address_allowed(origin: Optional[str], networks: Sequence[IpNetwork]) -> bool:
    if not origin:
        return False
    address = _normalize_ip(origin)
    if address is None:
        return False
    return any(address.version == network.version and address in network for network in networks)


def is_service_key(candidate: str, service_key: str) -> bool:
    """Constant-time comparison. An empty configured key never matches."""
    if not service_key or not candidate:
        return False
    return hmac.compare_digest(candidate.encode("utf-8"), service_key.encode("utf-8"))


_CANONICAL_UUID = re.compile(r"[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}")


def canonical_user_id(value: Optional[str]) -> Optional[str]:
    """The lowercase hyphenated UUID in ``value`` (surrounding spaces ignored), or ``None``.

    Only the canonical 8-4-4-4-12 form is accepted; braces, ``urn:uuid:`` and the form
    without hyphens are not.
    """
    lowered = (value or "").strip().lower()
    return lowered if _CANONICAL_UUID.fullmatch(lowered) else None


def service_identity(
    candidate: str,
    service_key: str,
    origin: Optional[str],
    email: Optional[str],
    user_id: Optional[str],
    allowed: Sequence[IpNetwork],
) -> Optional[Identity]:
    """Identity for a service-key request, ``None`` when the key is not the service key.

    Raises ``AuthError(forbidden_origin)`` when the key matches but the origin, the e-mail or the
    user id (a canonical UUID, lowercased in the result) is missing or invalid. One error code for
    all of them, so a prober learns nothing about which check failed.
    """
    if not is_service_key(candidate, service_key):
        return None
    cleaned = (email or "").strip()
    uid = canonical_user_id(user_id)
    if not cleaned or uid is None or not address_allowed(origin, allowed):
        raise AuthError(FORBIDDEN_ORIGIN)
    return Identity(email=cleaned, user_id=uid)


@dataclass
class RocketAuthenticator:
    service_key: str
    allowed_addresses: tuple[IpNetwork, ...]
    key_status: KeyStatusClient
    port_to_listener: Mapping[int, str]
    admin_delegate: AdminDelegate
    make_token: TokenFactory
    # Called with the identity of each authenticated client request and whether it carries a key snapshot
    # (personal key) or not (service key). It records the Identity_Record (Requirement 1.7) and must not raise.
    on_identity: Optional[Callable[[Identity, bool], Awaitable[None]]] = None

    @property
    def key_cache(self) -> Optional[KeyCache]:
        """The Key_Cache the revocation route drops entries from."""
        return getattr(self.key_status, "_cache", None)

    async def authenticate(self, request: Any, api_key: Optional[str]) -> Any:
        api_key = _bearer(api_key)
        listener = self._listener(request)
        if listener == ADMIN:
            return await self.admin_delegate(request, api_key)
        if listener != CLIENT:
            raise AuthError(FORBIDDEN_ORIGIN)
        identity = service_identity(
            api_key,
            self.service_key,
            request.client.host if request.client else None,
            request.headers.get(EMAIL_HEADER),
            request.headers.get(USER_ID_HEADER),
            self.allowed_addresses,
        )
        personal = identity is None
        reported = True  # the service-key headers are a report of Rocket Web for this request
        if identity is None:
            identity, reported = await self.key_status.validate_with_source(api_key)
        if canonical_user_id(identity.user_id) is None:
            raise AuthError(IDENTITY_UNAVAILABLE)
        # Only what Rocket Web reported now: a Key_Cache hit carries the label of an earlier answer and would
        # overwrite a newer label from the other path.
        if self.on_identity is not None and reported:
            await self.on_identity(identity, personal)
        return self.make_token(identity)

    def _listener(self, request: Any) -> Optional[str]:
        server = request.scope.get("server")
        if not server or len(server) < 2 or not isinstance(server[1], int):
            return None
        return self.port_to_listener.get(server[1])


def _bearer(api_key: Optional[str]) -> str:
    """Key without a ``Bearer`` prefix. A request without credentials (``None``) gives ``""``."""
    if not api_key:
        return ""
    return api_key[7:].strip() if api_key.lower().startswith("bearer ") else api_key


def _proxy_exception(error: AuthError) -> Any:
    from litellm.proxy._types import ProxyException  # noqa: PLC0415

    return ProxyException(
        message=error.message,
        type="auth_error",
        param=None,
        code=error.status_code,
        openai_code=error.code,
    )


def _make_token(identity: Identity) -> Any:
    """Token of a validated identity: the User_Id is the subject, the e-mail only a label (Req 1.5)."""
    from litellm.proxy._types import UserAPIKeyAuth  # noqa: PLC0415

    return UserAPIKeyAuth(
        user_id=identity.user_id,
        end_user_id=identity.user_id,
        user_email=identity.email,
        user_role=USER_ROLE,
        api_key=None,
    )


async def _default_admin_delegate(request: Any, api_key: str) -> Any:
    """Master key or virtual key (the dashboard session is one), as the gateway checks them."""
    from litellm.proxy import proxy_server  # noqa: PLC0415
    from litellm.proxy._types import LitellmUserRoles, UserAPIKeyAuth  # noqa: PLC0415
    from litellm.proxy.auth.auth_checks import get_key_object, get_user_object  # noqa: PLC0415
    from litellm.proxy.utils import hash_token  # noqa: PLC0415

    token = _bearer(api_key)
    if not token:
        raise AuthError(INVALID_TOKEN)
    master = proxy_server.master_key
    if master and is_service_key(token, master):
        return UserAPIKeyAuth(
            api_key=master,
            user_role=LitellmUserRoles.PROXY_ADMIN,
            user_id=proxy_server.litellm_proxy_admin_name,
        )
    try:
        found = await get_key_object(
            hashed_token=hash_token(token),
            prisma_client=proxy_server.prisma_client,
            user_api_key_cache=proxy_server.user_api_key_cache,
            proxy_logging_obj=proxy_server.proxy_logging_obj,
        )
    except Exception:  # noqa: BLE001 - unknown key, database down: the key is not accepted
        raise AuthError(INVALID_TOKEN) from None
    if found.user_role is not None or not found.user_id:
        return found
    # A virtual key carries no role: the role (and e-mail) of a dashboard session belong to its owner.
    try:
        owner = await get_user_object(
            user_id=found.user_id,
            prisma_client=proxy_server.prisma_client,
            user_api_key_cache=proxy_server.user_api_key_cache,
            user_id_upsert=False,
            proxy_logging_obj=proxy_server.proxy_logging_obj,
        )
    except Exception:  # noqa: BLE001 - no owner row: the key keeps no role
        owner = None
    return with_owner(found, owner, LitellmUserRoles)


def with_owner(token: Any, owner: Any, roles: Any) -> Any:
    """The key with the role and e-mail of its owner's row, when the key has none. ``roles`` is the role enum."""
    role = getattr(owner, "user_role", None)
    if token.user_role is not None or role not in {r.value for r in roles}:
        return token
    update: dict[str, Any] = {"user_role": roles(role)}
    if not token.user_email and getattr(owner, "user_email", None):
        update["user_email"] = owner.user_email
    return token.model_copy(update=update)


def build_authenticator(
    env: Optional[Mapping[str, str]] = None,
    *,
    config: Optional[GatewayConfig] = None,
    admin_delegate: Optional[AdminDelegate] = None,
    make_token: Optional[TokenFactory] = None,
    key_status: Optional[KeyStatusClient] = None,
) -> RocketAuthenticator:
    env = os.environ if env is None else env
    config = config or GatewayConfig.from_env(env)
    client = key_status or KeyStatusClient(
        env.get("PLEIADES_ROCKET_WEB_URL", ""),
        cache=KeyCache(cache_seconds_from_env(env)),
    )
    return RocketAuthenticator(
        service_key=env.get("PLEIADES_ROCKET_WEB_SERVICE_KEY", ""),
        allowed_addresses=parse_addresses(env.get("PLEIADES_ROCKET_WEB_ADDRESSES")),
        key_status=client,
        port_to_listener=config.port_to_listener,
        admin_delegate=admin_delegate or _default_admin_delegate,
        make_token=make_token or _make_token,
    )


_authenticator: Optional[RocketAuthenticator] = None


def install_authenticator(authenticator: RocketAuthenticator) -> None:
    """Make ``custom_auth`` use ``authenticator``, the one whose Key_Cache the revocation route drops.

    Without it the gateway entry point builds its own authenticator with a second Key_Cache, and a revoked key
    stays valid on the chat routes until that cache expires.
    """
    global _authenticator
    _authenticator = authenticator


def _shared_authenticator() -> RocketAuthenticator:
    """The authenticator of the canonical module, built on first use when none was installed.

    The gateway loads ``custom_auth`` from the file next to its config (``spec_from_file_location``), which makes
    a second copy of this module outside ``sys.modules``. Reading the canonical module keeps both on the
    authenticator installed by ``server.app``.
    """
    import importlib  # noqa: PLC0415

    canonical = importlib.import_module(__name__)
    if canonical._authenticator is None:
        canonical._authenticator = build_authenticator()
    return canonical._authenticator


async def custom_auth(request: Any, api_key: Optional[str]) -> Any:
    """Entry point called by the gateway."""
    try:
        return await _shared_authenticator().authenticate(request, api_key)
    except AuthError as error:
        raise _proxy_exception(error) from None
