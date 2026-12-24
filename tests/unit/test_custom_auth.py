import asyncio
from types import SimpleNamespace

import httpx
import pytest

from server.auth.custom_auth import (
    EMAIL_HEADER,
    USER_ID_HEADER,
    RocketAuthenticator,
    address_allowed,
    build_authenticator,
    parse_addresses,
)
from server.auth.key_status import AuthError, KeyStatusClient
from server.config import GatewayConfig

SERVICE_KEY = "svc-" + "k" * 24
PERSONAL_KEY = "sk-" + "p" * 32
EMAIL = "person" + chr(64) + "example.test"
OTHER_EMAIL = "other" + chr(64) + "example.test"
USER_ID = "3f2b8c1e-5a4d-4e6f-9b7a-0c1d2e3f4a5b"
KEY_ID = "0b0c9a52-3f0e-4a57-9d3e-5f5a1c1d2e3f"
ALLOWED = "192.0.2.10"
CONFIG = GatewayConfig(client_port=4000, worker_port=4001, admin_port=4443)


def _request(port=4000, host=ALLOWED, email=EMAIL, user_id=USER_ID):
    headers = {EMAIL_HEADER: email} if email is not None else {}
    if user_id is not None:
        headers[USER_ID_HEADER] = user_id
    return SimpleNamespace(
        scope={"server": ("127.0.0.1", port)},
        client=SimpleNamespace(host=host) if host else None,
        headers=headers,
    )


def _auth(key_status_handler=None, delegate=None):
    handler = key_status_handler or (lambda r: httpx.Response(200, json={"id": "0b0c9a52-3f0e-4a57-9d3e-5f5a1c1d2e3f", "email": EMAIL, "role": "user"}))
    env = {
        "PLEIADES_ROCKET_WEB_SERVICE_KEY": SERVICE_KEY,
        "PLEIADES_ROCKET_WEB_ADDRESSES": "192.0.2.0/28, 2001:db8::/64",
        "PLEIADES_ROCKET_WEB_URL": "http://rocket.invalid",
    }
    client = KeyStatusClient("http://rocket.invalid", transport=httpx.MockTransport(handler))

    async def default_delegate(request, key):
        return ("admin", key)

    return build_authenticator(
        env,
        config=CONFIG,
        admin_delegate=delegate or default_delegate,
        make_token=lambda identity: ("token", identity.user_id, identity.email),
        key_status=client,
    )


def _run(auth: RocketAuthenticator, request, key):
    return asyncio.run(auth.authenticate(request, key))


def test_service_key_from_allowed_origin_authenticates_header_email():
    assert _run(_auth(), _request(), SERVICE_KEY) == ("token", USER_ID, EMAIL)


def test_service_key_accepts_bearer_prefix_and_trims_email():
    assert _run(_auth(), _request(email=f"  {EMAIL} "), f"Bearer {SERVICE_KEY}") == ("token", USER_ID, EMAIL)


@pytest.mark.parametrize("host", ["198.51.100.7", None, "not-an-ip"])
def test_service_key_from_other_origin_is_forbidden(host):
    with pytest.raises(AuthError) as info:
        _run(_auth(), _request(host=host), SERVICE_KEY)
    assert info.value.code == "forbidden_origin"
    assert info.value.status_code == 403


@pytest.mark.parametrize("email", [None, "", "   "])
def test_service_key_without_email_is_forbidden(email):
    with pytest.raises(AuthError) as info:
        _run(_auth(), _request(email=email), SERVICE_KEY)
    assert info.value.code == "forbidden_origin"


def test_service_key_without_user_id_is_forbidden():
    with pytest.raises(AuthError) as info:
        _run(_auth(), _request(user_id=None), SERVICE_KEY)
    assert info.value.code == "forbidden_origin"
    assert info.value.status_code == 403


@pytest.mark.parametrize(
    "user_id",
    ["", "   ", "not-a-uuid", USER_ID.replace("-", ""), "{" + USER_ID + "}", "urn:uuid:" + USER_ID, USER_ID + "0", EMAIL],
)
def test_service_key_with_invalid_user_id_is_forbidden(user_id):
    with pytest.raises(AuthError) as info:
        _run(_auth(), _request(user_id=user_id), SERVICE_KEY)
    assert info.value.code == "forbidden_origin"


def test_service_key_user_id_is_lowercased_in_the_identity():
    from server.auth.custom_auth import service_identity

    networks = parse_addresses("192.0.2.0/28")
    identity = service_identity(SERVICE_KEY, SERVICE_KEY, ALLOWED, EMAIL, USER_ID.upper(), networks)
    assert identity.user_id == USER_ID
    assert identity.email == EMAIL


def test_service_key_never_reaches_the_key_status_endpoint():
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(200, json={"id": "0b0c9a52-3f0e-4a57-9d3e-5f5a1c1d2e3f", "email": OTHER_EMAIL, "role": "user"})

    assert _run(_auth(handler), _request(), SERVICE_KEY) == ("token", USER_ID, EMAIL)
    assert calls == []


def test_personal_key_uses_key_status_email_and_ignores_header():
    assert _run(_auth(), _request(host="198.51.100.7", email=OTHER_EMAIL), PERSONAL_KEY) == ("token", KEY_ID, EMAIL)


def test_personal_key_errors_are_mapped():
    auth = _auth(lambda r: httpx.Response(401))
    with pytest.raises(AuthError) as info:
        _run(auth, _request(), PERSONAL_KEY)
    assert info.value.code == "invalid_token"


def test_admin_listener_delegates_and_rejects_the_service_key_path():
    seen = []

    async def delegate(request, key):
        seen.append(key)
        raise AuthError("invalid_token")

    with pytest.raises(AuthError):
        _run(_auth(delegate=delegate), _request(port=4443), SERVICE_KEY)
    assert seen == [SERVICE_KEY]


@pytest.mark.parametrize("key", [None, "", "Bearer ", "Bearer    "])
def test_request_without_credentials_is_invalid_token_not_a_crash(key):
    calls = []

    def handler(request):
        calls.append(request)
        return httpx.Response(200, json={"id": "0b0c9a52-3f0e-4a57-9d3e-5f5a1c1d2e3f", "email": EMAIL, "role": "user"})

    with pytest.raises(AuthError) as info:
        _run(_auth(handler), _request(), key)
    assert info.value.code == "invalid_token"
    assert info.value.status_code == 401
    assert calls == []


@pytest.mark.parametrize("key", [None, ""])
def test_admin_listener_without_credentials_reaches_the_delegate_with_an_empty_key(key):
    seen = []

    async def delegate(request, token):
        seen.append(token)
        raise AuthError("invalid_token")

    with pytest.raises(AuthError):
        _run(_auth(delegate=delegate), _request(port=4443), key)
    assert seen == [""]


def test_unknown_listener_and_worker_listener_are_refused():
    for port in (4001, 9999):
        with pytest.raises(AuthError) as info:
            _run(_auth(), _request(port=port), PERSONAL_KEY)
        assert info.value.code == "forbidden_origin"


def test_empty_configured_service_key_never_matches():
    auth = _auth()
    auth.service_key = ""
    with pytest.raises(AuthError) as info:
        _run(auth, _request(), "")
    assert info.value.code == "invalid_token"


def test_address_matching_handles_ipv4_mapped_and_versions():
    networks = parse_addresses("192.0.2.0/28, 2001:db8::/64")
    assert address_allowed("::ffff:192.0.2.5", networks)
    assert address_allowed("2001:db8::1", networks)
    assert not address_allowed("192.0.2.200", networks)
    assert not address_allowed("", networks)
    assert not address_allowed(ALLOWED, ())


class _Role(str, __import__("enum").Enum):
    ADMIN = "proxy_admin"
    USER = "internal_user"


def _key(**fields):
    from pydantic import BaseModel

    class Key(BaseModel):
        user_id: str | None = None
        user_role: _Role | None = None
        user_email: str | None = None

    return Key(**fields)


def test_dashboard_session_key_takes_the_role_and_email_of_its_owner():
    from server.auth.custom_auth import with_owner

    owner = SimpleNamespace(user_role="proxy_admin", user_email="owner-mail")
    token = with_owner(_key(user_id="owner"), owner, _Role)
    assert token.user_role is _Role.ADMIN
    assert token.user_email == "owner-mail"


def test_owner_role_never_overrides_the_key_role_or_invents_one():
    from server.auth.custom_auth import with_owner

    admin = SimpleNamespace(user_role="proxy_admin", user_email=None)
    assert with_owner(_key(user_id="o", user_role=_Role.USER), admin, _Role).user_role is _Role.USER
    assert with_owner(_key(user_id="o"), None, _Role).user_role is None
    assert with_owner(_key(user_id="o"), SimpleNamespace(user_role="superuser"), _Role).user_role is None


def test_token_carries_the_user_id_as_subject_and_the_email_only_as_a_label():
    pytest.importorskip("litellm")
    from server.auth.custom_auth import _make_token
    from server.auth.key_status import Identity

    token = _make_token(Identity(email=EMAIL, user_id=USER_ID))
    assert (token.user_id, token.end_user_id, token.user_email) == (USER_ID, USER_ID, EMAIL)


def test_identity_without_a_canonical_user_id_is_identity_unavailable():
    from server.auth.key_status import Identity

    class _NoId:
        async def validate_with_source(self, key):
            return Identity(email=EMAIL, user_id=None), True

    auth = _auth()
    auth.key_status = _NoId()
    with pytest.raises(AuthError) as info:
        _run(auth, _request(host="198.51.100.7"), PERSONAL_KEY)
    assert info.value.code == "identity_unavailable"


def test_auto_hook_reads_the_user_id_not_the_email():
    pytest.importorskip("litellm")
    from server.provider.auto_hook import _user_id_of

    assert _user_id_of(SimpleNamespace(user_id=USER_ID, user_email=EMAIL)) == USER_ID
    assert _user_id_of(SimpleNamespace(user_id=None, end_user_id=EMAIL, user_email=EMAIL)) == ""


def test_each_authenticated_client_request_reports_its_identity_with_the_path():
    seen = []

    async def on_identity(identity, key_snapshot):
        seen.append((identity.user_id, identity.email, key_snapshot))

    auth = _auth()
    auth.on_identity = on_identity
    _run(auth, _request(), SERVICE_KEY)
    _run(auth, _request(email=None, user_id=None), PERSONAL_KEY)
    assert seen == [(USER_ID, EMAIL, False), (KEY_ID, EMAIL, True)]


def test_a_key_cache_hit_is_not_reported_as_a_new_identity():
    from server.auth.key_status import KeyCache

    seen = []

    async def on_identity(identity, key_snapshot):
        seen.append(identity.email)

    handler = lambda r: httpx.Response(200, json={"id": KEY_ID, "email": EMAIL, "role": "user"})  # noqa: E731
    auth = build_authenticator(
        {"PLEIADES_ROCKET_WEB_SERVICE_KEY": SERVICE_KEY, "PLEIADES_ROCKET_WEB_ADDRESSES": "192.0.2.0/28"},
        config=CONFIG,
        make_token=lambda identity: identity.user_id,
        key_status=KeyStatusClient("http://rocket.invalid", cache=KeyCache(30), transport=httpx.MockTransport(handler)),
    )
    auth.on_identity = on_identity
    _run(auth, _request(email=None, user_id=None), PERSONAL_KEY)
    _run(auth, _request(email=None, user_id=None), PERSONAL_KEY)
    assert seen == [EMAIL]
