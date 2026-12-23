"""The service key is valid only from the right origin and with an e-mail (and a valid user id).


The reference model is written from the requirement, not from ``custom_auth``:
a request carrying the service key is accepted if and only if its origin is in
``PLEIADES_ROCKET_WEB_ADDRESSES`` and the e-mail header is present and not blank. The
authenticated user is then the (trimmed) header e-mail. Any other key never takes the
service-key path: the e-mail comes from the key-status endpoint and the header is ignored.
Addresses are built at run time from integers, so no address literal is stored here.
"""

from __future__ import annotations

import asyncio
import ipaddress
from types import SimpleNamespace

import httpx
from hypothesis import given, settings, strategies as st

from server.auth.custom_auth import EMAIL_HEADER, USER_ID_HEADER, build_authenticator
from server.auth.key_status import AuthError, KeyStatusClient
from server.config import GatewayConfig

AT = chr(64)
SERVICE_KEY = "svc-" + "k" * 24
CONFIG = GatewayConfig(client_port=4000, worker_port=4001, admin_port=4443)
# Two ranges (one per IP version) from the documentation blocks, built at run time.
V4_NET = ipaddress.ip_network((int(ipaddress.IPv4Address("0.0.0.0")) + (192 << 24) + (2 << 8), 28))
V6_NET = ipaddress.ip_network((int(ipaddress.IPv6Address("::")) + (0x2001 << 112) + (0xDB8 << 96), 64))
ALLOWED_RAW = f"{V4_NET}, {V6_NET}"
KEY_STATUS_EMAIL = "keystatus" + AT + "example.test"
USER_ID = "3f2b8c1e-5a4d-4e6f-9b7a-0c1d2e3f4a5b"

local_part = st.text(alphabet="abcdefghijklmnopqrstuvwxyz0123456789._-", min_size=1, max_size=12)
emails = st.builds(lambda name: f"{name}{AT}example.test", local_part)
header_emails = st.one_of(
    st.none(),
    st.sampled_from(["", " ", "   "]),
    emails,
    st.builds(lambda e, a, b: " " * a + e + " " * b, emails, st.integers(0, 3), st.integers(0, 3)),
)
credentials = st.sampled_from(["service", "wrong", "personal", "bearer-service"])


@st.composite
def origins(draw):
    kind = draw(st.sampled_from(["v4-in", "v4-out", "v6-in", "v6-out", "mapped-in", "mapped-out", "missing"]))
    if kind == "missing":
        return None
    if kind.startswith("v4"):
        inside = V4_NET.network_address + draw(st.integers(0, V4_NET.num_addresses - 1))
        outside = ipaddress.IPv4Address(draw(st.integers(0, 2**32 - 1)))
        return str(inside if kind.endswith("in") else outside)
    if kind.startswith("v6"):
        inside = V6_NET.network_address + draw(st.integers(0, 2**64 - 1))
        outside = ipaddress.IPv6Address(draw(st.integers(0, 2**128 - 1)))
        return str(inside if kind.endswith("in") else outside)
    inside = V4_NET.network_address + draw(st.integers(0, V4_NET.num_addresses - 1))
    outside = ipaddress.IPv4Address(draw(st.integers(0, 2**32 - 1)))
    return "::ffff:" + str(inside if kind.endswith("in") else outside)


def _origin_allowed(origin):
    """Reference model of the origin rule, from the ranges only."""
    if origin is None:
        return False
    address = ipaddress.ip_address(origin)
    if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped is not None:
        address = address.ipv4_mapped
    return address in V4_NET or address in V6_NET


def _authenticate(credential, origin, email):
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(200, json={"id": "0b0c9a52-3f0e-4a57-9d3e-5f5a1c1d2e3f", "email": KEY_STATUS_EMAIL, "role": "user"})

    env = {
        "PLEIADES_ROCKET_WEB_SERVICE_KEY": SERVICE_KEY,
        "PLEIADES_ROCKET_WEB_ADDRESSES": ALLOWED_RAW,
        "PLEIADES_ROCKET_WEB_URL": "http://rocket.invalid",
    }
    client = KeyStatusClient("http://rocket.invalid", transport=httpx.MockTransport(handler))

    async def admin_delegate(request, key):  # pragma: no cover - client listener only
        raise AssertionError("client listener must not reach the admin flow")

    auth = build_authenticator(
        env,
        config=CONFIG,
        admin_delegate=admin_delegate,
        make_token=lambda identity: ("token", identity.user_id, identity.email),
        key_status=client,
    )
    key = {
        "service": SERVICE_KEY,
        "bearer-service": f"Bearer {SERVICE_KEY}",
        "wrong": SERVICE_KEY[:-1] + "x",
        "personal": "sk-" + "p" * 32,
    }[credential]
    request = SimpleNamespace(
        scope={"server": ("127.0.0.1", 4000)},
        client=SimpleNamespace(host=origin) if origin is not None else None,
        headers={USER_ID_HEADER: USER_ID, **({EMAIL_HEADER: email} if email is not None else {})},
    )
    try:
        result = asyncio.run(auth.authenticate(request, key))
    except AuthError as error:
        return error, calls
    return result, calls


@settings(max_examples=100, deadline=None)
@given(credential=credentials, origin=origins(), email=header_emails)
def test_service_key_is_valid_only_from_the_right_origin_with_an_email(credential, origin, email):
    result, calls = _authenticate(credential, origin, email)
    is_service = credential in ("service", "bearer-service")
    if is_service:
        assert calls == []  # the service key never reaches key-status
        usable_email = (email or "").strip()
        if _origin_allowed(origin) and usable_email:
            assert result == ("token", USER_ID, usable_email)
        else:
            assert isinstance(result, AuthError)
            assert result.code == "forbidden_origin"
            assert result.status_code == 403
    else:
        # Never the service-key path: identity comes from key-status, header and origin are ignored.
        assert len(calls) == 1
        assert result == ("token", "0b0c9a52-3f0e-4a57-9d3e-5f5a1c1d2e3f", KEY_STATUS_EMAIL)
