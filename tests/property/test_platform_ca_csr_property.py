"""Property test for the CSR command in scripts/platform-ca.py.

CSR content

For any set of DNS names (and IP addresses), the CSR written by ``csr`` is
signed by the key kept in the store and requests exactly those names.
"""
from __future__ import annotations

import importlib.util
import ipaddress
import itertools
import shutil
import tempfile
from pathlib import Path

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import serialization
from hypothesis import HealthCheck, given, settings, strategies as st

_PATH = Path(__file__).resolve().parents[2] / "scripts" / "platform-ca.py"
_spec = importlib.util.spec_from_file_location("platform_ca_csr", _PATH)
platform_ca = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(platform_ca)

_PASSPHRASE = "test-passphrase"
_counter = itertools.count()

_LABEL = st.text(alphabet="abcdefghijklmnopqrstuvwxyz0123456789", min_size=1, max_size=10)
# The last label always contains a letter, so the name is never read as an IP address.
_TLD = st.text(alphabet="abcdefghijklmnopqrstuvwxyz", min_size=2, max_size=6)
_DNS = st.builds(
    lambda labels, tld: ".".join([*labels, tld]),
    st.lists(_LABEL, min_size=0, max_size=3),
    _TLD,
)
_IPV4 = st.builds(lambda n: str(ipaddress.IPv4Address(n)), st.integers(0, 2**32 - 1))


@pytest.fixture(scope="module")
def store():
    base = Path(tempfile.mkdtemp(prefix="plt-csr-")).resolve()
    original = platform_ca.getpass.getpass
    platform_ca.getpass.getpass = lambda prompt="": _PASSPHRASE
    try:
        assert platform_ca.main(["init", "--store", str(base / "ca"), "--years", "1"]) == 0
        yield base / "ca"
    finally:
        platform_ca.getpass.getpass = original
        shutil.rmtree(base, ignore_errors=True)


@settings(
    max_examples=15,
    deadline=None,
    suppress_health_check=[HealthCheck.function_scoped_fixture],
)
@given(
    dns=st.lists(_DNS, min_size=1, max_size=4, unique=True),
    ips=st.lists(_IPV4, min_size=0, max_size=2, unique=True),
)
def test_csr_signed_by_kept_key_and_requests_exact_names(store, dns, ips):
    server = f"srv{next(_counter)}"
    argv = ["csr", "--store", str(store), "--server", server]
    for name in dns:
        argv += ["--dns", name]
    for ip in ips:
        argv += ["--ip", ip]
    assert platform_ca.main(argv) == 0

    folder = store / "servers" / server
    csr = x509.load_pem_x509_csr((folder / "server.csr").read_bytes())
    key = serialization.load_pem_private_key((folder / "server.key").read_bytes(), None)

    # Signed by the kept key: self-signature valid and public key equals the key's.
    assert csr.is_signature_valid
    spki = serialization.PublicFormat.SubjectPublicKeyInfo
    der = serialization.Encoding.DER
    assert csr.public_key().public_bytes(der, spki) == key.public_key().public_bytes(der, spki)

    # Requests exactly the given names.
    san = csr.extensions.get_extension_for_class(x509.SubjectAlternativeName).value
    assert sorted(san.get_values_for_type(x509.DNSName)) == sorted(dns)
    assert sorted(str(i) for i in san.get_values_for_type(x509.IPAddress)) == sorted(ips)
    assert len(list(san)) == len(dns) + len(ips)
