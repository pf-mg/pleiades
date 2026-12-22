"""Unit tests for scripts/platform-ca-codesign.py (code-signing certificate)."""
from __future__ import annotations

import datetime as dt
import importlib.util
from pathlib import Path

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from cryptography.hazmat.primitives.serialization import pkcs12
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

_PATH = Path(__file__).resolve().parents[2] / "scripts" / "platform-ca-codesign.py"
_spec = importlib.util.spec_from_file_location("platform_ca_codesign_unit", _PATH)
codesign = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(codesign)

NOW = dt.datetime(2026, 12, 16, tzinfo=dt.timezone.utc)


def _make_ca(years: int = 10):
    key = ec.generate_private_key(ec.SECP384R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "Test CA")])
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(NOW)
        .not_valid_after(NOW + dt.timedelta(days=365 * years))
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
        .sign(key, hashes.SHA384())
    )
    return cert, key


def _leaf(ca, days: int = 365):
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    return key, codesign.build_codesign_certificate(ca, key, "Rocket Desktop", NOW, days)


def test_certificate_is_code_signing_only():
    ca = _make_ca()
    _, cert = _leaf(ca)
    assert cert.extensions.get_extension_for_class(x509.BasicConstraints).value.ca is False
    eku = cert.extensions.get_extension_for_class(x509.ExtendedKeyUsage).value
    assert list(eku) == [ExtendedKeyUsageOID.CODE_SIGNING]
    usage = cert.extensions.get_extension_for_class(x509.KeyUsage).value
    assert usage.digital_signature and not usage.key_cert_sign and not usage.key_encipherment
    assert cert.issuer == ca[0].subject
    cert.verify_directly_issued_by(ca[0])


def test_validity_is_capped_at_one_year():
    _, cert = _leaf(_make_ca(), days=3650)
    assert cert.not_valid_after_utc - cert.not_valid_before_utc == dt.timedelta(days=365)


def test_validity_is_capped_by_the_ca():
    ca = _make_ca(years=1)
    short_ca = (ca[0], ca[1])
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    later = NOW + dt.timedelta(days=300)
    cert = codesign.build_codesign_certificate(short_ca, key, "Rocket Desktop", later, 365)
    assert cert.not_valid_after_utc == ca[0].not_valid_after_utc


def test_expired_ca_is_refused():
    ca = _make_ca(years=1)
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    with pytest.raises(ValueError):
        codesign.build_codesign_certificate(ca, key, "Rocket Desktop", NOW + dt.timedelta(days=4000), 365)


def test_invalid_names_are_refused():
    ca = _make_ca()
    key = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    for bad in ("", "x" * 65):
        with pytest.raises(ValueError):
            codesign.build_codesign_certificate(ca, key, bad, NOW, 365)


def test_pfx_round_trip_needs_the_password():
    ca = _make_ca()
    key, cert = _leaf(ca)
    data = codesign._pfx_bytes(key, cert, ca[0], "Rocket Desktop", b"a-long-password")
    loaded_key, loaded_cert, extra = pkcs12.load_key_and_certificates(data, b"a-long-password")
    assert loaded_cert == cert
    assert [c.subject for c in extra] == [ca[0].subject]
    assert loaded_key.private_numbers() == key.private_numbers()
    with pytest.raises(ValueError):
        pkcs12.load_key_and_certificates(data, b"wrong-password")
