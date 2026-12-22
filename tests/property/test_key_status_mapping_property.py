"""Property 2: key-status mapping requires a usable identity."""

import uuid

import httpx
from hypothesis import given, settings, strategies as st

from server.auth.key_status import AuthError, _map_response

_ids = st.one_of(
    st.uuids().map(str),
    st.uuids().map(lambda u: str(u).upper()),
    st.uuids().map(lambda u: u.hex),
    st.uuids().map(lambda u: f"urn:uuid:{u}"),
    st.text(max_size=12),
    st.none(),
    st.integers(),
)
_emails = st.one_of(st.text(max_size=10), st.none(), st.integers())
_roles = st.sampled_from(["user", "admin", "other", None])


def _valid_id(value):
    if not isinstance(value, str):
        return None
    try:
        parsed = uuid.UUID(value.strip())
    except ValueError:
        return None
    text = str(parsed)
    return text if value.strip().lower() == text else None


@settings(max_examples=200)
@given(_ids, _emails, _roles)
def test_mapping_requires_canonical_id_and_email(raw_id, email, role):
    """**Validates: Requirements 1.3, 1.4**"""
    body = {"id": raw_id, "email": email, "role": role}
    response = httpx.Response(200, json=body)
    uid = _valid_id(raw_id)
    usable = uid is not None and isinstance(email, str) and email.strip() != "" and role in ("user", "admin")
    if usable:
        identity = _map_response(response)
        assert identity.user_id == uid and identity.email == email and identity.role == role
    else:
        try:
            _map_response(response)
        except AuthError as error:
            assert error.code == "identity_unavailable"
        else:
            raise AssertionError("expected AuthError")
