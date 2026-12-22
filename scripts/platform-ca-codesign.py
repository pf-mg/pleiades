#!/usr/bin/env python3
"""Issue a code-signing certificate from the Platform_CA.

The certificate is meant for signing the Rocket Desktop installers (MSI/EXE).
It uses its own new key, never a server key, and carries only the
"Code Signing" extended key usage.

Both secrets are typed at the terminal and never stored by this script:
  1. the Platform_CA key passphrase (same prompt as ``platform-ca.py issue``);
  2. a new password that protects the exported ``.pfx``.

Output (folder ``<store>/codesign``, owner-only access):
  rocket-codesign.pfx   private key + certificate + CA, protected by the password
  rocket-codesign.crt   public certificate only

Usage:
  python scripts/platform-ca-codesign.py [--store DIR] [--name CN] [--days N]
"""
from __future__ import annotations

import argparse
import datetime as dt
import getpass
import hashlib
import importlib.util
import sys
from pathlib import Path

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.serialization import pkcs12
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

MAX_CODESIGN_DAYS = 365
DEFAULT_NAME = "Rocket Desktop"

_spec = importlib.util.spec_from_file_location(
    "platform_ca", Path(__file__).with_name("platform-ca.py")
)
platform_ca = importlib.util.module_from_spec(_spec)
sys.modules["platform_ca"] = platform_ca
_spec.loader.exec_module(platform_ca)


def build_codesign_certificate(
    ca,
    key: rsa.RSAPrivateKey,
    name: str,
    now: dt.datetime,
    days: int = MAX_CODESIGN_DAYS,
) -> x509.Certificate:
    """Build a code-signing certificate signed by the CA.

    ``ca`` is ``(ca_certificate, ca_private_key)``. Validity is
    ``min(days, 365 days, time left on the CA)``.
    """
    ca_cert, ca_key = ca
    if not name or len(name) > 64:
        raise ValueError("the certificate name must have 1 to 64 characters")
    if now.tzinfo is None:
        now = now.replace(tzinfo=dt.timezone.utc)
    not_after = min(
        now + dt.timedelta(days=min(int(days), MAX_CODESIGN_DAYS)),
        ca_cert.not_valid_after_utc,
    )
    if not_after <= now:
        raise ValueError("the CA is expired at the requested time")
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, name)])
    return (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(ca_cert.subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now)
        .not_valid_after(not_after)
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(
            x509.KeyUsage(
                digital_signature=True,
                content_commitment=False,
                key_encipherment=False,
                data_encipherment=False,
                key_agreement=False,
                key_cert_sign=False,
                crl_sign=False,
                encipher_only=False,
                decipher_only=False,
            ),
            critical=True,
        )
        .add_extension(
            x509.ExtendedKeyUsage([ExtendedKeyUsageOID.CODE_SIGNING]), critical=False
        )
        .add_extension(
            x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False
        )
        .add_extension(
            x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()),
            critical=False,
        )
        .sign(ca_key, hashes.SHA256())
    )


def _ask_pfx_password() -> bytes:
    first = getpass.getpass("New password for the .pfx file: ")
    second = getpass.getpass("Repeat the password: ")
    if first != second:
        raise platform_ca.CaError("the passwords do not match")
    if len(first) < 8:
        raise platform_ca.CaError("the .pfx password must have at least 8 characters")
    return first.encode("utf-8")


def _pfx_bytes(key, cert, ca_cert, name: str, password: bytes) -> bytes:
    encryption = (
        serialization.PrivateFormat.PKCS12.encryption_builder()
        .kdf_rounds(600000)
        .key_cert_algorithm(pkcs12.PBES.PBESv2SHA256AndAES256CBC)
        .hmac_hash(hashes.SHA256())
        .build(password)
    )
    return pkcs12.serialize_key_and_certificates(
        name.encode("utf-8"), key, cert, [ca_cert], encryption
    )


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--store", default=None, help="CA folder (default ~/.rocket-platform/ca)")
    parser.add_argument("--name", default=DEFAULT_NAME, help="certificate common name")
    parser.add_argument("--days", type=int, default=MAX_CODESIGN_DAYS)
    args = parser.parse_args(argv)
    try:
        store = platform_ca._store_path(args.store)
        if platform_ca.inside_git_tree(store):
            raise platform_ca.CaError(f"{store} is inside a git repository; refusing to write keys there")
        now = platform_ca._utcnow()
        ca = platform_ca._load_ca(store)
        password = _ask_pfx_password()
        key = rsa.generate_private_key(public_exponent=65537, key_size=3072)
        cert = build_codesign_certificate(ca, key, args.name, now, args.days)
        folder = store / "codesign"
        platform_ca._make_private_dir(folder)
        pfx = folder / "rocket-codesign.pfx"
        crt = folder / "rocket-codesign.crt"
        platform_ca._write_file(pfx, _pfx_bytes(key, cert, ca[0], args.name, password), 0o600)
        platform_ca._write_file(crt, platform_ca._pem(cert), 0o644)
        platform_ca._restrict(pfx, directory=False)
        sha1 = hashlib.sha1(cert.public_bytes(serialization.Encoding.DER)).hexdigest().upper()
        print(f"PFX:         {pfx}")
        print(f"Certificate: {crt}")
        print(f"Valid until: {cert.not_valid_after_utc.isoformat()}")
        print(f"SHA-1:       {sha1}")
        platform_ca._print_ca_warning(ca[0], now)
        return 0
    except platform_ca.CaError as error:
        print(f"error: {error}", file=sys.stderr)
        return 1
    except (ValueError, KeyboardInterrupt) as error:
        print(f"error: {error or 'cancelled'}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
