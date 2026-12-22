"""Property 1: service-key subject parsing is total and UUID-gated.

The reference model is written from the requirement: ``service_identity`` returns an identity
with a canonical-lowercase-UUID ``user_id`` and the given e-mail if and only if the service key
matches, the user id header is present and parses as a canonical UUID (any letter case), the
e-mail is not blank and the origin is allowed. Every other combination raises
``AuthError(forbidden_origin)``, and a key that is not the service key yields ``None``.
Addresses are built at run time from integers, so no address literal is stored here.

**Validates: Requirements 1.1, 1.2**
"""

from __future__ import annotations

import ipaddress
import uuid

import pytest
from hypothesis import given, settings, strategies as st

from server.auth.custom_auth import service_identity
from server.auth.key_status import AuthError

AT = chr(64)
SERVICE_KEY = "svc-" + "k" * 24
NET = ipaddress.ip_network(((192 << 24) + (2 << 8), 28))
ALLOWED = (NET,)
INSIDE = str(NET.network_address + 5)
OUTSIDE = str(ipaddress.IPv4Address((198 << 24) + (51 << 16) + (100 << 8) + 7))

valid_ids = st.uuids().map(lambda value: str(value)).flatmap(
    lambda text: st.sampled_from([text, text.upper(), text.swapcase()])
)
malformed_ids = st.one_of(
    st.none(),
    st.sampled_from(["", " ", "not-a-uuid", "{}"]),
    st.uuids().map(lambda value: value.hex),
    st.uuids().map(lambda value: "{" + str(value) + "}"),
    st.uuids().map(lambda value: "urn:uuid:" + str(value)),
    st.uuids().map(lambda value: str(value) + "0"),
    st.uuids().map(lambda value: str(value)[:-1]),
    st.text(max_size=40),
)
user_ids = st.one_of(valid_ids, malformed_ids)
emails = st.one_of(
    st.none(),
    st.sampled_from(["", " ", "   "]),
    st.text(alphabet="abcdefghijklmnopqrstuvwxyz0123456789._-", min_size=1, max_size=10).map(
        lambda name: f"{name}{AT}example.test"
    ),
)
origins = st.sampled_from([INSIDE, OUTSIDE, None, "not-an-ip"])
credentials = st.sampled_from([SERVICE_KEY, SERVICE_KEY[:-1] + "x", ""])


def _is_uuid(text):
    if text is None:
        return False
    stripped = text.strip()
    try:
        return str(uuid.UUID(stripped)) == stripped.lower()
    except ValueError:
        return False


@settings(max_examples=200, deadline=None)
@given(credential=credentials, origin=origins, email=emails, user_id=user_ids)
def test_service_identity_is_total_and_uuid_gated(credential, origin, email, user_id):
    if credential != SERVICE_KEY:
        assert service_identity(credential, SERVICE_KEY, origin, email, user_id, ALLOWED) is None
        return
    usable_email = (email or "").strip()
    expected_ok = _is_uuid(user_id) and bool(usable_email) and origin == INSIDE
    if expected_ok:
        identity = service_identity(credential, SERVICE_KEY, origin, email, user_id, ALLOWED)
        assert identity.user_id == user_id.strip().lower()
        assert identity.user_id == str(uuid.UUID(identity.user_id))
        assert identity.email == usable_email
    else:
        with pytest.raises(AuthError) as info:
            service_identity(credential, SERVICE_KEY, origin, email, user_id, ALLOWED)
        assert info.value.code == "forbidden_origin"
        assert info.value.status_code == 403
