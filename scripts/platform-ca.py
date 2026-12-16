#!/usr/bin/env python3
"""Platform CA tool: creates the Platform_CA and issues server certificates.

Only the Python standard library and ``cryptography`` are used.
Commands: init, issue, renew, show, csr, trust add, install-institutional, deploy.
Only ``deploy`` uses the network (through the system ``ssh``/``scp``).
"""

from __future__ import annotations

import argparse
import base64
import datetime as dt
import getpass
import hashlib
import ipaddress
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Iterable

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID

MAX_SERVER_DAYS = 397
CA_WARN_DAYS = 180


def inside_git_tree(path: str | Path) -> bool:
    """True when ``path`` or one of its ancestors contains a ``.git`` entry."""
    current = Path(path).expanduser().absolute()
    for candidate in (current, *current.parents):
        if (candidate / ".git").exists():
            return True
    return False


def _split_ca(ca):
    """Accept ``(cert, key)`` or an object with ``.cert`` and ``.key``."""
    if isinstance(ca, tuple):
        return ca
    return ca.cert, ca.key


def _general_name(name) -> x509.GeneralName:
    if isinstance(name, (ipaddress.IPv4Address, ipaddress.IPv6Address)):
        return x509.IPAddress(name)
    try:
        return x509.IPAddress(ipaddress.ip_address(name))
    except ValueError:
        return x509.DNSName(str(name))


def build_server_certificate(
    ca,
    key: ec.EllipticCurvePrivateKey,
    names: Iterable,
    now: dt.datetime,
    days: int = MAX_SERVER_DAYS,
) -> x509.Certificate:
    """Build a server certificate signed by the CA.

    ``ca`` is ``(ca_certificate, ca_private_key)``. ``key`` is the server key.
    ``names`` are IP addresses (objects or text) and DNS names, used exactly as
    given. Validity is ``min(days, 397 days, time left on the CA)``.
    """
    ca_cert, ca_key = _split_ca(ca)
    sans = [_general_name(n) for n in names]
    if not sans:
        raise ValueError("at least one name is required")
    if now.tzinfo is None:
        now = now.replace(tzinfo=dt.timezone.utc)
    not_after = min(
        now + dt.timedelta(days=min(int(days), MAX_SERVER_DAYS)),
        ca_cert.not_valid_after_utc,
    )
    if not_after <= now:
        raise ValueError("the CA is expired at the requested time")

    first = sans[0].value
    common_name = str(first)
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, common_name[:64])])
    builder = (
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
            x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False
        )
        .add_extension(x509.SubjectAlternativeName(sans), critical=False)
        .add_extension(
            x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False
        )
        .add_extension(
            x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()),
            critical=False,
        )
    )
    return builder.sign(ca_key, hashes.SHA256())


def fingerprint(cert: x509.Certificate) -> str:
    """SHA-256 of the DER certificate, 64 lowercase hex characters."""
    return cert.fingerprint(hashes.SHA256()).hex()


def spki_pin(cert: x509.Certificate) -> str:
    """Base64 SHA-256 of the SubjectPublicKeyInfo (curl ``sha256//`` pin)."""
    spki = cert.public_key().public_bytes(
        serialization.Encoding.DER, serialization.PublicFormat.SubjectPublicKeyInfo
    )
    return base64.b64encode(hashlib.sha256(spki).digest()).decode("ascii")


def days_left(cert: x509.Certificate, now: dt.datetime) -> int:
    """Whole days until the certificate expires (negative once expired)."""
    if now.tzinfo is None:
        now = now.replace(tzinfo=dt.timezone.utc)
    return (cert.not_valid_after_utc - now).days


# ---------------------------------------------------------------------------
# Commands
# ---------------------------------------------------------------------------

DEFAULT_STORE = Path("~/.rocket-platform/ca")
DEFAULT_CA_NAME = "Rocket Platform CA"
_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,62}$")


class CaError(Exception):
    """A user-facing failure; the message is printed without a traceback."""


def _utcnow() -> dt.datetime:
    return dt.datetime.now(dt.timezone.utc)


def _store_path(value: str | Path | None) -> Path:
    return Path(value if value else DEFAULT_STORE).expanduser().absolute()


def _restrict(path: Path, *, directory: bool) -> None:
    """Limit access to the current user (0700/0600, or an ACL on Windows)."""
    if os.name == "nt":
        user = os.environ.get("USERNAME", "")
        domain = os.environ.get("USERDOMAIN", "")
        account = f"{domain}\\{user}" if domain and user else user
        if not account:
            raise CaError("cannot determine the current Windows user for the ACL")
        grant = f"{account}:(OI)(CI)F" if directory else f"{account}:F"
        result = subprocess.run(
            ["icacls", str(path), "/inheritance:r", "/grant:r", grant],
            capture_output=True,
            text=True,
        )
        if result.returncode != 0:
            raise CaError(f"could not restrict access to {path}")
    else:
        os.chmod(path, 0o700 if directory else 0o600)


def _make_private_dir(path: Path) -> None:
    path.mkdir(parents=True, exist_ok=True)
    _restrict(path, directory=True)


def _write_file(path: Path, data: bytes, mode: int = 0o600) -> None:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, mode)
    with os.fdopen(fd, "wb") as handle:
        handle.write(data)
    if os.name != "nt":
        os.chmod(path, mode)


def _pem(cert: x509.Certificate) -> bytes:
    return cert.public_bytes(serialization.Encoding.PEM)


def _check_name(name: str) -> str:
    if not _NAME_RE.match(name or ""):
        raise CaError("server name must use letters, digits, '.', '_' or '-'")
    return name


def _ask_new_passphrase() -> bytes:
    first = getpass.getpass("CA key passphrase: ")
    second = getpass.getpass("Repeat the passphrase: ")
    if first != second:
        raise CaError("the passphrases do not match")
    if not first:
        raise CaError("the passphrase must not be empty")
    return first.encode("utf-8")


def _load_ca(store: Path):
    cert_path, key_path = store / "ca.crt", store / "ca.key"
    if not cert_path.is_file() or not key_path.is_file():
        raise CaError(f"no Platform_CA found in {store}; run 'init' first")
    cert = x509.load_pem_x509_certificate(cert_path.read_bytes())
    key_data = key_path.read_bytes()
    for attempt in range(3):
        passphrase = getpass.getpass("CA key passphrase: ").encode("utf-8")
        try:
            return cert, serialization.load_pem_private_key(key_data, passphrase)
        except (ValueError, TypeError):
            if attempt < 2:
                print("Wrong passphrase, try again.", file=sys.stderr)
    raise CaError("wrong passphrase or damaged CA key")


def _ca_warning(cert: x509.Certificate, now: dt.datetime) -> str | None:
    left = days_left(cert, now)
    if left <= CA_WARN_DAYS:
        return f"WARNING: the Platform_CA expires in {left} days; plan its replacement."
    return None


def _print_ca_warning(cert: x509.Certificate, now: dt.datetime) -> None:
    message = _ca_warning(cert, now)
    if message:
        print(message)


def _sans(cert: x509.Certificate) -> list[str]:
    try:
        ext = cert.extensions.get_extension_for_class(x509.SubjectAlternativeName)
    except x509.ExtensionNotFound:
        return []
    values = ext.value
    return [str(v) for v in values.get_values_for_type(x509.IPAddress)] + list(
        values.get_values_for_type(x509.DNSName)
    )


def _write_server(
    store: Path,
    name: str,
    ca,
    names: list[str],
    now: dt.datetime,
    *,
    keep_bundle: bool,
) -> x509.Certificate:
    ca_cert, _ = ca
    key = ec.generate_private_key(ec.SECP256R1())
    leaf = build_server_certificate(ca, key, names, now)
    folder = store / "servers" / name
    _make_private_dir(store / "servers")
    _make_private_dir(folder)
    _write_file(folder / "server.crt", _pem(leaf) + _pem(ca_cert), 0o600)
    _write_file(
        folder / "server.key",
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        ),
        0o600,
    )
    if not (keep_bundle and (folder / "trust-bundle.pem").is_file()):
        _write_file(folder / "trust-bundle.pem", _pem(ca_cert), 0o600)
    _write_file(folder / "platform-ca.crt", _pem(ca_cert), 0o600)
    for file in ("server.crt", "server.key", "trust-bundle.pem", "platform-ca.crt"):
        _restrict(folder / file, directory=False)
    return leaf


def _report_server(folder: Path, leaf: x509.Certificate, ca_cert, now) -> None:
    print(f"Server folder: {folder}")
    print(f"Certificate:   {folder / 'server.crt'}")
    print(f"Names:         {', '.join(_sans(leaf))}")
    print(f"Valid until:   {leaf.not_valid_after_utc.isoformat()}")
    print(f"Fingerprint:   {fingerprint(leaf)}")
    _print_ca_warning(ca_cert, now)


def cmd_init(args) -> int:
    store = _store_path(args.store)
    if inside_git_tree(store):
        raise CaError(f"{store} is inside a Git working tree; choose another --store")
    if (store / "ca.crt").exists() or (store / "ca.key").exists():
        raise CaError(f"a Platform_CA already exists in {store}; nothing was changed")
    if args.years < 1:
        raise CaError("--years must be at least 1")
    passphrase = _ask_new_passphrase()

    now = _utcnow()
    key = ec.generate_private_key(ec.SECP384R1())
    subject = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, args.name[:64])])
    cert = (
        x509.CertificateBuilder()
        .subject_name(subject)
        .issuer_name(subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(minutes=5))
        .not_valid_after(now + dt.timedelta(days=args.years * 365 + args.years // 4))
        .add_extension(x509.BasicConstraints(ca=True, path_length=0), critical=True)
        .add_extension(
            x509.KeyUsage(
                digital_signature=False,
                content_commitment=False,
                key_encipherment=False,
                data_encipherment=False,
                key_agreement=False,
                key_cert_sign=True,
                crl_sign=True,
                encipher_only=False,
                decipher_only=False,
            ),
            critical=True,
        )
        .add_extension(
            x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False
        )
        .sign(key, hashes.SHA384())
    )

    _make_private_dir(store)
    _write_file(store / "ca.crt", _pem(cert), 0o600)
    _write_file(
        store / "ca.key",
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.BestAvailableEncryption(passphrase),
        ),
        0o600,
    )
    _restrict(store / "ca.crt", directory=False)
    _restrict(store / "ca.key", directory=False)

    print(f"Platform_CA certificate: {store / 'ca.crt'}")
    print(
        f"Valid: {cert.not_valid_before_utc.isoformat()} to "
        f"{cert.not_valid_after_utc.isoformat()}"
    )
    print(f"CA_Fingerprint (SHA-256): {fingerprint(cert)}")
    return 0


def cmd_issue(args) -> int:
    store = _store_path(args.store)
    name = _check_name(args.server)
    names = list(args.ip or []) + list(args.dns or [])
    if not names:
        raise CaError("give at least one --ip or --dns")
    for ip in args.ip or []:
        try:
            ipaddress.ip_address(ip)
        except ValueError:
            raise CaError(f"not an IP address: {ip}") from None
    folder = store / "servers" / name
    if (folder / "server.crt").exists():
        raise CaError(f"server '{name}' already exists; use 'renew'")
    ca = _load_ca(store)
    now = _utcnow()
    leaf = _write_server(store, name, ca, names, now, keep_bundle=False)
    _report_server(folder, leaf, ca[0], now)
    return 0


def cmd_renew(args) -> int:
    store = _store_path(args.store)
    name = _check_name(args.server)
    folder = store / "servers" / name
    crt = folder / "server.crt"
    if not crt.is_file():
        raise CaError(f"server '{name}' not found in {store}")
    old = x509.load_pem_x509_certificate(crt.read_bytes())
    names = _sans(old)
    ca = _load_ca(store)
    now = _utcnow()
    leaf = _write_server(store, name, ca, names, now, keep_bundle=True)
    _report_server(folder, leaf, ca[0], now)
    return 0


def cmd_show(args) -> int:
    store = _store_path(args.store)
    ca_path = store / "ca.crt"
    if not ca_path.is_file():
        raise CaError(f"no Platform_CA found in {store}")
    now = _utcnow()

    def describe(label: str, cert: x509.Certificate) -> None:
        print(f"{label}")
        print(f"  Subject:     {cert.subject.rfc4514_string()}")
        sans = _sans(cert)
        if sans:
            print(f"  Names:       {', '.join(sans)}")
        print(f"  Expires:     {cert.not_valid_after_utc.isoformat()}")
        print(f"  Fingerprint: {fingerprint(cert)}")

    ca_cert = x509.load_pem_x509_certificate(ca_path.read_bytes())
    describe("Platform_CA", ca_cert)
    servers = store / "servers"
    if servers.is_dir():
        for folder in sorted(p for p in servers.iterdir() if p.is_dir()):
            crt = folder / "server.crt"
            if crt.is_file():
                leaf = x509.load_pem_x509_certificate(crt.read_bytes())
                describe(f"Server {folder.name}", leaf)
    _print_ca_warning(ca_cert, now)
    return 0


def _server_folder(store: Path, server: str) -> Path:
    name = _check_name(server)
    folder = store / "servers" / name
    if not folder.is_dir():
        raise CaError(f"server '{name}' not found in {store}")
    return folder


def _read_certs(path: str | Path, label: str) -> list[x509.Certificate]:
    try:
        data = Path(path).expanduser().read_bytes()
    except OSError as exc:
        raise CaError(f"cannot read the {label} file {path}: {exc.strerror}") from None
    try:
        certs = x509.load_pem_x509_certificates(data)
    except ValueError:
        raise CaError(f"the {label} file {path} has no valid PEM certificate") from None
    if not certs:
        raise CaError(f"the {label} file {path} has no valid PEM certificate")
    return certs


def _add_to_bundle(folder: Path, roots: list[x509.Certificate]) -> int:
    """Append roots missing from the Trust_Bundle; return how many were added."""
    bundle = folder / "trust-bundle.pem"
    existing = bundle.read_bytes() if bundle.is_file() else b""
    known = {fingerprint(c) for c in x509.load_pem_x509_certificates(existing)} if existing.strip() else set()
    data = existing
    if data and not data.endswith(b"\n"):
        data += b"\n"
    added = 0
    for cert in roots:
        fp = fingerprint(cert)
        if fp in known:
            continue
        known.add(fp)
        data += _pem(cert)
        added += 1
    if added:
        _write_file(bundle, data, 0o600)
        _restrict(bundle, directory=False)
    return added


def cmd_csr(args) -> int:
    store = _store_path(args.store)
    name = _check_name(args.server)
    dns = list(args.dns or [])
    ips = list(args.ip or [])
    if not dns and not ips:
        raise CaError("give at least one --dns (or --ip)")
    for ip in ips:
        try:
            ipaddress.ip_address(ip)
        except ValueError:
            raise CaError(f"not an IP address: {ip}") from None
    folder = store / "servers" / name
    if (folder / "server.key").exists() or (folder / "server.csr").exists():
        raise CaError(f"server '{name}' already has a key or CSR; nothing was changed")
    _load_ca(store)  # same passphrase check as issue/renew

    key = ec.generate_private_key(ec.SECP256R1())
    names = ips + dns
    first = names[0]
    csr = (
        x509.CertificateSigningRequestBuilder()
        .subject_name(
            x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, str(first)[:64])])
        )
        .add_extension(
            x509.SubjectAlternativeName([_general_name(n) for n in names]),
            critical=False,
        )
        .sign(key, hashes.SHA256())
    )
    _make_private_dir(store / "servers")
    _make_private_dir(folder)
    _write_file(
        folder / "server.key",
        key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        ),
        0o600,
    )
    _write_file(folder / "server.csr", csr.public_bytes(serialization.Encoding.PEM), 0o600)
    _restrict(folder / "server.key", directory=False)
    _restrict(folder / "server.csr", directory=False)
    print(f"Key kept in:  {folder / 'server.key'}")
    print(f"CSR for the institution IT: {folder / 'server.csr'}")
    print(f"Names:        {', '.join(names)}")
    return 0


def cmd_trust_add(args) -> int:
    store = _store_path(args.store)
    folder = _server_folder(store, args.server)
    roots = _read_certs(args.file, "root")
    added = _add_to_bundle(folder, roots)
    print(f"Trust_Bundle: {folder / 'trust-bundle.pem'}")
    print(f"Roots added: {added}" + ("" if added else " (already present)"))
    for cert in roots:
        print(f"  {cert.subject.rfc4514_string()}  {fingerprint(cert)}")
    return 0


def cmd_install_institutional(args) -> int:
    store = _store_path(args.store)
    folder = _server_folder(store, args.server)
    key_path = folder / "server.key"
    if not key_path.is_file():
        raise CaError(f"no key for '{args.server}'; run 'csr' first")
    chain = _read_certs(args.cert, "certificate")
    roots = _read_certs(args.root, "root")
    try:
        key = serialization.load_pem_private_key(key_path.read_bytes(), None)
    except (ValueError, TypeError):
        raise CaError("the server key is damaged or encrypted") from None
    spki = serialization.PublicFormat.SubjectPublicKeyInfo
    der = serialization.Encoding.DER
    if chain[0].public_key().public_bytes(der, spki) != key.public_key().public_bytes(
        der, spki
    ):
        raise CaError("the certificate does not match the key made by 'csr'; nothing was changed")

    _write_file(folder / "server.crt", b"".join(_pem(c) for c in chain), 0o600)
    _restrict(folder / "server.crt", directory=False)
    added = _add_to_bundle(folder, roots)
    print(f"Server folder: {folder}")
    print(f"Certificate:   {folder / 'server.crt'}")
    print(f"Names:         {', '.join(_sans(chain[0]))}")
    print(f"Valid until:   {chain[0].not_valid_after_utc.isoformat()}")
    print(f"Fingerprint:   {fingerprint(chain[0])}")
    print(f"Roots added to the Trust_Bundle: {added}")
    return 0


REMOTE_TLS_DIR = "/etc/rocket-platform/tls"
PROXY_GID = 65532
# (file name, mode on the server). The CA key is never in this list.
DEPLOY_FILES = (
    ("server.crt", "0644"),
    ("server.key", "0640"),
    ("trust-bundle.pem", "0644"),
    ("platform-ca.crt", "0644"),
)
_USER_RE = re.compile(r"^[A-Za-z_][A-Za-z0-9_.-]{0,31}$")
_HOST_RE = re.compile(
    r"^(?=.{1,253}$)[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?"
    r"(\.[A-Za-z0-9]([A-Za-z0-9-]{0,61}[A-Za-z0-9])?)*$"
)


def parse_target(value: str) -> tuple[str, str]:
    """Validate ``USER@HOST`` and return ``(user, host)``.

    Only conservative characters are accepted, so the value can neither inject
    shell syntax nor start with ``-`` and be read as an ssh/scp option.
    """
    if not isinstance(value, str) or value.count("@") != 1:
        raise CaError("--to must look like USER@HOST")
    user, host = value.split("@")
    if not _USER_RE.match(user):
        raise CaError("invalid user in --to")
    try:
        ipaddress.ip_address(host)
    except ValueError:
        if not _HOST_RE.match(host):
            raise CaError("invalid host in --to") from None
    return user, host


def _default_runner(argv: list[str]) -> int:
    return subprocess.run(argv, check=False).returncode


def _deploy_sources(folder: Path) -> list[tuple[Path, str, str]]:
    """Resolve the files to send; each must be a regular file inside ``folder``."""
    root = folder.resolve()
    result = []
    for name, mode in DEPLOY_FILES:
        path = folder / name
        if path.is_symlink():
            raise CaError(f"{name} is a symbolic link; refusing to send it")
        real = path.resolve()
        if real.parent != root:
            raise CaError(f"{name} is outside the server folder; refusing to send it")
        if not real.is_file():
            raise CaError(f"{name} not found in {folder}")
        result.append((real, name, mode))
    return result


def cmd_deploy(args, runner=None) -> int:
    run = runner or getattr(args, "runner", None) or _default_runner
    store = _store_path(args.store)
    folder = _server_folder(store, args.server)
    user, host = parse_target(args.to)
    files = _deploy_sources(folder)

    ssh_host = f"{user}@{host}"
    scp_host = f"{user}@[{host}]" if ":" in host else ssh_host
    tmp = f"/tmp/rocket-tls-{os.urandom(8).hex()}"

    def ssh(command: str, tty: bool = False) -> None:
        argv = ["ssh"] + (["-t"] if tty else []) + ["--", ssh_host, command]
        if run(argv) != 0:
            raise CaError("a remote command failed; the server was not fully updated")

    ssh(f"umask 077 && mkdir {tmp}")
    try:
        argv = ["scp", "-q", "--"] + [str(p) for p, _, _ in files] + [f"{scp_host}:{tmp}/"]
        if run(argv) != 0:
            raise CaError("scp failed; the server was not updated")
        steps = [f"sudo install -d -o root -g root -m 0755 {REMOTE_TLS_DIR}"]
        for _, name, mode in files:
            group = PROXY_GID if name == "server.key" else 0
            steps.append(
                f"sudo install -o root -g {group} -m {mode} {tmp}/{name} {REMOTE_TLS_DIR}/{name}"
            )
        ssh(" && ".join(steps), tty=True)
    finally:
        run(["ssh", "--", ssh_host, f"rm -rf {tmp}"])
    print(f"Deployed {len(files)} files to {ssh_host}:{REMOTE_TLS_DIR}")
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="platform-ca.py", description="Platform CA tool"
    )
    sub = parser.add_subparsers(dest="command", required=True)

    def add_store(p: argparse.ArgumentParser) -> None:
        p.add_argument("--store", default=None, help=f"CA folder (default {DEFAULT_STORE})")

    p = sub.add_parser("init", help="create the Platform_CA")
    add_store(p)
    p.add_argument("--name", default=DEFAULT_CA_NAME)
    p.add_argument("--years", type=int, default=10)
    p.set_defaults(func=cmd_init)

    p = sub.add_parser("issue", help="issue a server certificate")
    add_store(p)
    p.add_argument("--server", required=True)
    p.add_argument("--ip", action="append", default=[])
    p.add_argument("--dns", action="append", default=[])
    p.set_defaults(func=cmd_issue)

    p = sub.add_parser("renew", help="renew a server certificate with a new key")
    add_store(p)
    p.add_argument("--server", required=True)
    p.set_defaults(func=cmd_renew)

    p = sub.add_parser("csr", help="create a key and a CSR for the institution IT")
    add_store(p)
    p.add_argument("--server", required=True)
    p.add_argument("--dns", action="append", default=[])
    p.add_argument("--ip", action="append", default=[])
    p.set_defaults(func=cmd_csr)

    trust = sub.add_parser("trust", help="manage a server Trust_Bundle")
    trust_sub = trust.add_subparsers(dest="trust_command", required=True)
    p = trust_sub.add_parser("add", help="append an institutional root")
    add_store(p)
    p.add_argument("--server", required=True)
    p.add_argument("file", help="PEM file with the root certificate")
    p.set_defaults(func=cmd_trust_add)

    p = sub.add_parser(
        "install-institutional",
        help="install the institutional certificate chain next to the 'csr' key",
    )
    add_store(p)
    p.add_argument("--server", required=True)
    p.add_argument("--cert", required=True, help="PEM file: certificate (and intermediates)")
    p.add_argument("--root", required=True, help="PEM file: institutional root")
    p.set_defaults(func=cmd_install_institutional)

    p = sub.add_parser("deploy", help="copy a server's certificate files over SSH")
    add_store(p)
    p.add_argument("--server", required=True)
    p.add_argument("--to", required=True, metavar="USER@HOST")
    p.set_defaults(func=cmd_deploy)

    p = sub.add_parser("show", help="show the CA and server certificates")
    add_store(p)
    p.set_defaults(func=cmd_show)
    return parser


def main(argv: list[str] | None = None, runner=None) -> int:
    args = build_parser().parse_args(argv)
    args.runner = runner
    try:
        return args.func(args)
    except CaError as exc:
        print(f"error: {exc}", file=sys.stderr)
        return 1
    except KeyboardInterrupt:
        print("cancelled", file=sys.stderr)
        return 130


if __name__ == "__main__":
    sys.exit(main())
