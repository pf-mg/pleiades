"""Bootstrap pin decision.

`chain_matches(chain, pin)` accepts exactly when some certificate of the chain has the pinned SHA-256 fingerprint.
Certificates are generated at run time.

"""

from __future__ import annotations

import datetime as dt
import hashlib

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID
from hypothesis import given, settings, strategies as st

from server.workers.bootstrap import chain_matches

_KEY = ec.generate_private_key(ec.SECP256R1())
_NOW = dt.datetime(2030, 1, 1, tzinfo=dt.timezone.utc)


def _der(cn: str, serial: int) -> bytes:
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)])
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(_KEY.public_key())
        .serial_number(serial)
        .not_valid_before(_NOW)
        .not_valid_after(_NOW + dt.timedelta(days=30))
        .sign(_KEY, hashes.SHA256())
    )
    return cert.public_bytes(serialization.Encoding.DER)


_certs = st.builds(
    _der,
    st.text(alphabet="abcdefghijklmnopqrstuvwxyz0123456789.-", min_size=1, max_size=20),
    st.integers(1, 2**63),
)


def _fingerprint(der: bytes) -> str:
    return hashlib.sha256(der).hexdigest()


def _format(fp: str, upper: bool, colons: bool) -> str:
    if upper:
        fp = fp.upper()
    if colons:
        fp = ":".join(fp[i : i + 2] for i in range(0, len(fp), 2))
    return fp


@settings(max_examples=100, deadline=None)
@given(
    chain=st.lists(_certs, min_size=1, max_size=5),
    data=st.data(),
    upper=st.booleans(),
    colons=st.booleans(),
)
def test_accepts_when_a_chain_certificate_has_the_pin(chain, data, upper, colons):
    member = data.draw(st.sampled_from(chain))
    assert chain_matches(chain, _format(_fingerprint(member), upper, colons))


@settings(max_examples=100, deadline=None)
@given(
    chain=st.lists(_certs, max_size=5),
    other=_certs,
    upper=st.booleans(),
    colons=st.booleans(),
)
def test_rejects_when_no_chain_certificate_has_the_pin(chain, other, upper, colons):
    pin = _format(_fingerprint(other), upper, colons)
    expected = any(_fingerprint(c) == _fingerprint(other) for c in chain)
    assert chain_matches(chain, pin) == expected


@settings(max_examples=100, deadline=None)
@given(
    chain=st.lists(_certs, min_size=1, max_size=3),
    pin=st.one_of(st.text(max_size=80), st.just(""), st.integers(0, 63).map(lambda n: "a" * n)),
)
def test_malformed_pin_never_matches(chain, pin):
    normalized = pin.replace(":", "").strip().lower()
    well_formed = len(normalized) == 64 and set(normalized) <= set("0123456789abcdef")
    if well_formed:
        return
    assert not chain_matches(chain, pin)
