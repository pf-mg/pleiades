"""Issued server certificates match the request.

"""

from __future__ import annotations

import datetime as dt
import importlib.util
import ipaddress
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID
from hypothesis import HealthCheck, given, settings, strategies as st

_PATH = Path(__file__).resolve().parents[2] / "scripts" / "platform-ca.py"
_spec = importlib.util.spec_from_file_location("platform_ca", _PATH)
platform_ca = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(platform_ca)

UTC = dt.timezone.utc
_BASE = dt.datetime(2025, 1, 1, tzinfo=UTC)
_CA_DAYS = 3650


def _make_ca():
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Test CA")])
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(_BASE)
        .not_valid_after(_BASE + dt.timedelta(days=_CA_DAYS))
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
        .sign(key, hashes.SHA256())
    )
    return cert, key


CA_CERT, CA_KEY = _make_ca()
# Generating keys is slow relative to the other work; reuse a small pool.
_KEYS = [ec.generate_private_key(ec.SECP256R1()) for _ in range(4)]

_labels = st.from_regex(r"[a-z][a-z0-9]{0,10}", fullmatch=True)
_dns = st.builds(lambda a, b: f"{a}.{b}.test", _labels, _labels)
_ips = st.one_of(st.ip_addresses(v=4), st.ip_addresses(v=6)).map(str)
_names = st.lists(st.one_of(_dns, _ips), min_size=1, max_size=6, unique=True)
# From before the CA starts to well past its end (exercises the CA-expiry cap).
_now = st.integers(0, _CA_DAYS - 1).map(lambda d: _BASE + dt.timedelta(days=d, hours=1))
_days = st.integers(1, 800)


def _expected_sans(names):
    out = []
    for n in names:
        try:
            out.append(x509.IPAddress(ipaddress.ip_address(n)))
        except ValueError:
            out.append(x509.DNSName(n))
    return out


@settings(
    max_examples=25,
    deadline=None,
    suppress_health_check=[HealthCheck.too_slow],
)
@given(names=_names, now=_now, days=_days, idx=st.integers(0, 1))
def test_issued_certificate_matches_request(names, now, days, idx):
    key = _KEYS[idx]
    cert = platform_ca.build_server_certificate((CA_CERT, CA_KEY), key, names, now, days)

    # Verifies against the CA (signature and issuer).
    CA_CERT.public_key().verify(
        cert.signature, cert.tbs_certificate_bytes, ec.ECDSA(cert.signature_hash_algorithm)
    )
    assert cert.issuer == CA_CERT.subject

    # SANs are exactly the requested names, in order.
    san = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    assert list(san) == _expected_sans(names)

    # Validity bounds.
    assert cert.not_valid_before_utc == now
    assert cert.not_valid_after_utc - cert.not_valid_before_utc <= dt.timedelta(days=397)
    assert cert.not_valid_after_utc <= CA_CERT.not_valid_after_utc
    assert cert.not_valid_after_utc <= now + dt.timedelta(days=days)

    # Usage and constraints.
    eku = cert.extensions.get_extension_for_class(x509.ExtendedKeyUsage).value
    assert list(eku) == [ExtendedKeyUsageOID.SERVER_AUTH]
    bc = cert.extensions.get_extension_for_class(x509.BasicConstraints).value
    assert bc.ca is False

    # Renewal: same names, new key -> same SANs, different public key.
    new_key = _KEYS[2 + idx]
    renewed = platform_ca.build_server_certificate(
        (CA_CERT, CA_KEY), new_key, names, now, days
    )
    renewed_san = renewed.extensions.get_extension_for_class(
        x509.SubjectAlternativeName
    ).value
    assert list(renewed_san) == list(san)
    assert renewed.public_key().public_numbers() != cert.public_key().public_numbers()
