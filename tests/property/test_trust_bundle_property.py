"""A connection with ``client_context(bundle)`` succeeds exactly when the server certificate
chains to a root of the Trust_Bundle and its names match the host.


Everything is built at run time: fast ECDSA P-256 roots and leaf keys, certificates and bundle written in a
temporary folder per example, and a TLS server on 127.0.0.1 with a free port. The server certificate is
never a system root, so "chains to a system root" cannot hide a bundle failure.
"""

from __future__ import annotations

import socket
import ssl
import tempfile
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID
from hypothesis import HealthCheck, given, settings, strategies as st

from server.tls import client_context

POOL_SIZE = 4
_NOW = datetime.now(timezone.utc)


def _name(common_name: str) -> x509.Name:
    return x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, common_name)])


def _make_root(index: int) -> tuple[x509.Certificate, ec.EllipticCurvePrivateKey]:
    key = ec.generate_private_key(ec.SECP256R1())
    cert = (
        x509.CertificateBuilder()
        .subject_name(_name(f"Test Root {index}"))
        .issuer_name(_name(f"Test Root {index}"))
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(_NOW - timedelta(days=1))
        .not_valid_after(_NOW + timedelta(days=30))
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
        .add_extension(
            x509.KeyUsage(
                digital_signature=True, content_commitment=False, key_encipherment=False,
                data_encipherment=False, key_agreement=False, key_cert_sign=True, crl_sign=True,
                encipher_only=False, decipher_only=False,
            ),
            critical=True,
        )
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
        .sign(key, hashes.SHA256())
    )
    return cert, key


ROOTS = [_make_root(i) for i in range(POOL_SIZE)]


def _make_leaf(
    root: tuple[x509.Certificate, ec.EllipticCurvePrivateKey], dns_name: str
) -> tuple[x509.Certificate, ec.EllipticCurvePrivateKey]:
    ca_cert, ca_key = root
    key = ec.generate_private_key(ec.SECP256R1())
    cert = (
        x509.CertificateBuilder()
        .subject_name(_name(dns_name))
        .issuer_name(ca_cert.subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(_NOW - timedelta(days=1))
        .not_valid_after(_NOW + timedelta(days=30))
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(x509.SubjectAlternativeName([x509.DNSName(dns_name)]), critical=False)
        .add_extension(x509.ExtendedKeyUsage([x509.oid.ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
        .add_extension(
            x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_cert.public_key()), critical=False
        )
        .sign(ca_key, hashes.SHA256())
    )
    return cert, key


def _connect(server_context: ssl.SSLContext, client: ssl.SSLContext, server_hostname: str) -> bool:
    """Handshake against a one-shot TLS server on loopback; True when the client accepts the server."""
    listener = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    listener.bind(("127.0.0.1", 0))
    listener.listen(1)
    listener.settimeout(10)
    port = listener.getsockname()[1]

    def serve() -> None:
        try:
            raw, _ = listener.accept()
        except OSError:
            return
        try:
            raw.settimeout(10)
            with server_context.wrap_socket(raw, server_side=True) as tls:
                tls.recv(1)
        except (OSError, ssl.SSLError):
            pass
        finally:
            raw.close()

    thread = threading.Thread(target=serve, daemon=True)
    thread.start()
    try:
        with socket.create_connection(("127.0.0.1", port), timeout=10) as raw:
            with client.wrap_socket(raw, server_hostname=server_hostname) as tls:
                tls.sendall(b"x")
        return True
    except ssl.SSLCertVerificationError:
        return False
    finally:
        listener.close()
        thread.join(timeout=10)


host_labels = st.from_regex(r"[a-z][a-z0-9]{0,10}", fullmatch=True).map(lambda label: f"{label}.test")


@settings(max_examples=30, deadline=None, suppress_health_check=[HealthCheck.too_slow])
@given(
    bundle_indexes=st.sets(st.integers(0, POOL_SIZE - 1), min_size=1, max_size=POOL_SIZE - 1),
    issuer_index=st.integers(0, POOL_SIZE - 1),
    host=host_labels,
    cert_host=host_labels,
    names_match=st.booleans(),
)
def test_connection_succeeds_exactly_when_chain_and_name_are_valid(
    bundle_indexes: set[int], issuer_index: int, host: str, cert_host: str, names_match: bool
) -> None:
    cert_name = host if names_match else cert_host
    in_bundle = issuer_index in bundle_indexes
    expected = in_bundle and cert_name == host

    leaf, leaf_key = _make_leaf(ROOTS[issuer_index], cert_name)
    with tempfile.TemporaryDirectory() as folder:
        base = Path(folder)
        bundle = base / "trust-bundle.pem"
        bundle.write_bytes(
            b"".join(ROOTS[i][0].public_bytes(serialization.Encoding.PEM) for i in sorted(bundle_indexes))
        )
        cert_file = base / "server.crt"
        key_file = base / "server.key"
        cert_file.write_bytes(leaf.public_bytes(serialization.Encoding.PEM))
        key_file.write_bytes(
            leaf_key.private_bytes(
                serialization.Encoding.PEM,
                serialization.PrivateFormat.PKCS8,
                serialization.NoEncryption(),
            )
        )
        server_context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        server_context.load_cert_chain(str(cert_file), str(key_file))

        assert _connect(server_context, client_context(bundle), host) is expected
