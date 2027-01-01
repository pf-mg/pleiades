"""Integration test of the Pleiades stack behind its TLS proxy, with a CA created at run time.


Everything is generated in a temporary folder: the Platform_CA (``scripts/platform-ca.py``), the server certificates,
the compose override and the environment file. Nothing is committed and no secret is a fixed value. The stack runs
as its own compose project with its own container, network and volume names, so a Pleiades stack that is already
running is not touched. The test is skipped when Docker or the images are not available.

Only loopback and the documentation range 192.0.2.0/24 (RFC 5737) are used.
"""

from __future__ import annotations

import asyncio
import hashlib
import importlib.util
import json
import os
import secrets
import shutil
import socket
import ssl
import subprocess
import sys
import time
import warnings
from http.client import HTTPConnection, HTTPException, HTTPSConnection
from pathlib import Path

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import serialization

ROOT = Path(__file__).resolve().parents[2]
DEPLOY = ROOT / "deploy"
PROJECT = "pleiades-tls-it"
SUBNET = "192.0.2.0/24"
PROXY_ADDRESS = "192.0.2.250"  # fixed address far from the ones Docker hands out to the other containers
HOST = "127.0.0.1"
CA_PASSPHRASE = secrets.token_urlsafe(16)


_DOCKER_ENV_KEEP = {
    "PATH", "SYSTEMROOT", "COMSPEC", "PATHEXT", "WINDIR", "TEMP", "TMP", "TMPDIR",
    "USERPROFILE", "HOME", "APPDATA", "LOCALAPPDATA", "PROGRAMDATA", "PROGRAMFILES",
    "USER", "USERNAME", "XDG_RUNTIME_DIR", "SSH_AUTH_SOCK",
}


def _docker_env() -> dict[str, str]:
    """Environment for docker compose that does not depend on the developer's shell.

    Compose gives process variables priority over ``--env-file``, so an inherited PLEIADES_*, LITELLM_* or
    DATABASE_* value (for example one loaded from a repo-root .env by litellm) would override the test's own
    stack.env. Only what docker itself needs is kept.
    """
    return {
        k: v
        for k, v in os.environ.items()
        if k.upper() in _DOCKER_ENV_KEEP or k.upper().startswith("DOCKER_")
    }


def _docker_available() -> bool:
    if shutil.which("docker") is None:
        return False
    try:
        done = subprocess.run(
            ["docker", "compose", "version"], capture_output=True, timeout=30, check=False
        )
        info = subprocess.run(["docker", "info"], capture_output=True, timeout=60, check=False)
    except (OSError, subprocess.SubprocessError):
        return False
    return done.returncode == 0 and info.returncode == 0


pytestmark = pytest.mark.skipif(not _docker_available(), reason="docker is not available")


def _load_ca_tool():
    spec = importlib.util.spec_from_file_location("platform_ca_stack", ROOT / "scripts" / "platform-ca.py")
    module = importlib.util.module_from_spec(spec)
    sys.modules[spec.name] = module
    spec.loader.exec_module(module)
    return module


def _free_port() -> int:
    with socket.socket() as s:
        s.bind((HOST, 0))
        return s.getsockname()[1]


def _fingerprint(pem: bytes) -> str:
    cert = x509.load_pem_x509_certificate(pem)
    return hashlib.sha256(cert.public_bytes(serialization.Encoding.DER)).hexdigest()


class Stack:
    def __init__(self, work: Path, tls_dir: Path, ports: dict[str, int]) -> None:
        self.work = work
        self.tls_dir = tls_dir
        self.ports = ports

    def compose(self, *args: str, check: bool = True, timeout: int = 600) -> subprocess.CompletedProcess:
        cmd = [
            "docker", "compose", "-p", PROJECT, "--project-directory", str(DEPLOY),
            "--env-file", str(self.work / "stack.env"),
            "-f", str(DEPLOY / "docker-compose.yml"), "-f", str(self.work / "override.yml"),
            *args,
        ]
        return subprocess.run(
            cmd, capture_output=True, text=True, timeout=timeout, check=check, env=_docker_env()
        )


def _write_stack_files(work: Path, tls_dir: Path, ports: dict[str, int]) -> None:
    env = {
        "PLEIADES_BIND": HOST,
        "PLEIADES_PORT": ports["client"],
        "PLEIADES_WORKER_PORT": ports["worker"],
        "PLEIADES_ADMIN_PORT": ports["admin"],
        "PLEIADES_POSTGRES_PORT": ports["postgres"],
        "PLEIADES_SUBNET": SUBNET,
        "PLEIADES_PROXY_ADDRESS": PROXY_ADDRESS,
        "PLEIADES_TLS": "files",
        "PLEIADES_ADMIN_TLS": "files",
        "PLEIADES_TLS_DIR": tls_dir.as_posix(),
        "PLEIADES_MASTER_KEY": "sk-" + secrets.token_urlsafe(24),
        "PLEIADES_POSTGRES_PASSWORD": secrets.token_hex(16),
    }
    (work / "stack.env").write_text("".join(f"{k}={v}\n" for k, v in env.items()), encoding="utf-8")
    (work / "override.yml").write_text(
        f"""services:
  postgres:
    container_name: {PROJECT}-postgres
    healthcheck:
      start_period: 60s
      interval: 5s
      timeout: 10s
      retries: 30
  gateway:
    container_name: {PROJECT}-gateway
    # A loaded machine starts the gateway slowly. Generous health window so it is not declared unhealthy meanwhile.
    healthcheck:
      start_period: 300s
      interval: 10s
      retries: 30
  proxy:
    container_name: {PROJECT}-proxy
networks:
  pleiades:
    name: {PROJECT}
volumes:
  postgres-data:
    name: {PROJECT}-postgres
  proxy-data:
    name: {PROJECT}-caddy-data
  proxy-config:
    name: {PROJECT}-caddy-config
  runtime-installers:
    name: {PROJECT}-runtime-installers
""",
        encoding="utf-8",
    )


def _issue(ca_tool, store: Path, monkeypatch, server: str, renew: bool = False) -> Path:
    monkeypatch.setattr(ca_tool.getpass, "getpass", lambda prompt="": CA_PASSPHRASE)
    argv = ["renew" if renew else "issue", "--store", str(store), "--server", server]
    if not renew:
        argv += ["--ip", HOST, "--dns", "localhost"]
    assert ca_tool.main(argv) == 0
    return store / "servers" / server


def _install_files(folder: Path, tls_dir: Path) -> None:
    """Copy the files like ``deploy`` does, but into a local folder. Overwrite in place so the bind mount follows."""
    for name in ("server.crt", "server.key", "trust-bundle.pem", "platform-ca.crt"):
        (tls_dir / name).write_bytes((folder / name).read_bytes())
        (tls_dir / name).chmod(0o644)  # throw-away key; the proxy runs as another user than the test


def _client_context(bundle: Path) -> ssl.SSLContext:
    ctx = ssl.create_default_context(cafile=str(bundle))
    ctx.minimum_version = ssl.TLSVersion.TLSv1_2
    return ctx


def _served_fingerprint(port: int) -> str:
    """Fingerprint of the certificate the proxy presents, read without verification."""
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    with socket.create_connection((HOST, port), timeout=10) as raw, ctx.wrap_socket(raw, server_hostname=HOST) as tls:
        return hashlib.sha256(tls.getpeercert(binary_form=True)).hexdigest()


def _wait(predicate, timeout: float, what: str):
    deadline = time.monotonic() + timeout
    last: Exception | None = None
    while time.monotonic() < deadline:
        try:
            value = predicate()
            if value:
                return value
        except Exception as exc:  # noqa: BLE001 - polling
            last = exc
        time.sleep(2)
    raise AssertionError(f"timed out waiting for {what}: {last!r}")


@pytest.fixture(scope="module")
def stack(tmp_path_factory):
    ca_tool = _load_ca_tool()
    work = tmp_path_factory.mktemp("platform-tls")
    store = work / "ca-store"
    tls_dir = work / "tls"
    tls_dir.mkdir()
    ports = {"client": _free_port(), "worker": _free_port(), "admin": _free_port(), "postgres": _free_port()}

    mp = pytest.MonkeyPatch()
    mp.setattr(ca_tool.getpass, "getpass", lambda prompt="": CA_PASSPHRASE)
    try:
        assert ca_tool.main(["init", "--store", str(store)]) == 0
        folder = _issue(ca_tool, store, mp, "pilot")
        _install_files(folder, tls_dir)
        _write_stack_files(work, tls_dir, ports)
        s = Stack(work, tls_dir, ports)
        s.ca_tool, s.store, s.monkeypatch = ca_tool, store, mp
        s.bundle = tls_dir / "trust-bundle.pem"

        # Leftovers of an interrupted run (same project name) would collide on names, network and subnet.
        s.compose("down", "-v", "--remove-orphans", check=False)
        up = s.compose("up", "-d", "--wait", "--wait-timeout", "420", check=False)
        if up.returncode != 0:
            logs = s.compose("logs", "--no-color", "--tail", "80", check=False).stdout
            s.compose("down", "-v", "--remove-orphans", check=False)
            if "pull access denied" in up.stderr or "not found" in up.stderr or "unauthorized" in up.stderr:
                pytest.skip(f"stack images are not available: {up.stderr.strip()[-200:]}")
            pytest.fail(f"docker compose up failed:\n{up.stderr}\n--- container logs ---\n{logs}")
        try:
            def proxy_serves():
                return _served_fingerprint(ports["admin"])

            _wait(proxy_serves, 600, "the proxy to serve TLS on the panel port")
            yield s
        finally:
            logs = s.compose("logs", "--no-color", "--tail", "40", check=False).stdout
            s.compose("down", "-v", "--remove-orphans", check=False)
            if logs and sys.exc_info()[0] is not None:
                print(logs)
    finally:
        mp.undo()


def _https_get(stack: Stack, port: int, path: str = "/") -> tuple[int, dict[str, str]]:
    conn = HTTPSConnection(HOST, port, context=_client_context(stack.bundle), timeout=20)
    try:
        conn.request("GET", path, headers={"Host": "localhost"})
        resp = conn.getresponse()
        resp.read()
        return resp.status, {k.lower(): v for k, v in resp.getheaders()}
    finally:
        conn.close()


@pytest.mark.parametrize("name", ["client", "worker", "admin"])
def test_https_on_every_port_verified_by_generated_ca(stack, name):
    """HTTPS on 4000, 4001 and 4443 with the certificate from the TLS_Directory)."""
    status, _ = _https_get(stack, stack.ports[name])
    assert status < 600  # an HTTP answer arrived inside a TLS session verified against the generated CA
    served = _served_fingerprint(stack.ports[name])
    leaf = x509.load_pem_x509_certificate((stack.tls_dir / "server.crt").read_bytes())
    assert served == hashlib.sha256(leaf.public_bytes(serialization.Encoding.DER)).hexdigest()


@pytest.mark.parametrize("name", ["client", "worker", "admin"])
def test_clear_text_is_not_served(stack, name):
    """No clear-text listener)."""
    conn = HTTPConnection(HOST, stack.ports[name], timeout=10)
    try:
        try:
            conn.request("GET", "/")
            status = conn.getresponse().status
        except (OSError, HTTPException):
            return  # connection dropped: nothing was served in clear text
        # Caddy answers a plain request on a TLS port with 400 and never forwards it to the gateway.
        assert status == 400
    finally:
        conn.close()


def test_wss_on_the_worker_port(stack):
    """``wss`` reaches the gateway worker route; ``ws`` is not accepted)."""
    import websockets

    url = f"wss://localhost:{stack.ports['worker']}/pleiades/worker/ws"

    async def attempt():
        # Connect to the loopback address but verify the name "localhost", which is in the certificate.
        try:
            async with websockets.connect(
                url, ssl=_client_context(stack.bundle), host=HOST, open_timeout=20,
                additional_headers={"Authorization": "Bearer invalid"},
            ):
                return "open"
        except websockets.exceptions.InvalidStatus as exc:
            return exc.response.status_code
        except websockets.exceptions.ConnectionClosed as exc:
            return f"closed:{exc.rcvd.code if exc.rcvd else 'none'}"

    outcome = asyncio.run(attempt())
    # The TLS handshake and the upgrade request completed. The gateway refuses the invalid token (HTTP status or
    # a WebSocket close), which proves the request crossed the proxy to the gateway worker route.
    assert outcome != "open"

    async def clear():
        try:
            async with websockets.connect(f"ws://{HOST}:{stack.ports['worker']}/pleiades/worker/ws", open_timeout=10):
                return "open"
        except Exception as exc:  # noqa: BLE001
            return type(exc).__name__

    assert asyncio.run(clear()) != "open"


def test_hsts_on_the_panel(stack):
    """``Strict-Transport-Security`` of at least one year on the panel listener)."""
    _, headers = _https_get(stack, stack.ports["admin"])
    value = headers.get("strict-transport-security", "")
    assert value.startswith("max-age=")
    assert int(value.split("max-age=")[1].split(";")[0]) >= 31536000


def test_tls_1_2_accepted_and_1_1_refused(stack):
    """TLS 1.2 and TLS 1.3 only)."""
    for name in ("client", "worker", "admin"):
        port = stack.ports[name]
        ctx = _client_context(stack.bundle)
        ctx.maximum_version = ssl.TLSVersion.TLSv1_2
        with socket.create_connection((HOST, port), timeout=10) as raw, ctx.wrap_socket(raw, server_hostname="localhost") as tls:
            assert tls.version() == "TLSv1.2"

        legacy = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
        legacy.check_hostname = False
        legacy.verify_mode = ssl.CERT_NONE
        try:
            legacy.set_ciphers("ALL:@SECLEVEL=0")
            with warnings.catch_warnings():  # TLSv1 and TLSv1_1 are deprecated; offering them is the point
                warnings.simplefilter("ignore", DeprecationWarning)
                legacy.minimum_version = ssl.TLSVersion.TLSv1
                legacy.maximum_version = ssl.TLSVersion.TLSv1_1
        except (ssl.SSLError, ValueError):
            pytest.skip("this Python/OpenSSL build cannot offer TLS 1.1")
        refused = False
        try:
            with socket.create_connection((HOST, port), timeout=10) as raw, legacy.wrap_socket(raw, server_hostname=HOST):
                pass
        except ssl.SSLError as exc:
            if "NO_PROTOCOLS_AVAILABLE" in str(exc) or "no protocols" in str(exc).lower():
                pytest.skip("this Python/OpenSSL build cannot offer TLS 1.1")
            refused = True
        except OSError:
            refused = True
        assert refused, f"TLS 1.1 was accepted on port {port}"


def test_mounts_are_read_only(stack):
    """The TLS_Directory is mounted read-only in the proxy and the gateway)."""
    for service in ("proxy", "gateway"):
        container = f"{PROJECT}-{service}"
        out = subprocess.run(["docker", "inspect", container, "--format", "{{json .Mounts}}"],
                             capture_output=True, text=True, check=True).stdout
        mounts = [m for m in json.loads(out) if m["Destination"] == "/etc/rocket-platform/tls"]
        assert mounts and mounts[0]["RW"] is False, service


def test_certificate_swap_after_proxy_restart(stack):
    """A replaced certificate is used after ``docker compose restart proxy``)."""
    before = {name: _served_fingerprint(stack.ports[name]) for name in ("client", "worker", "admin")}
    folder = _issue(stack.ca_tool, stack.store, stack.monkeypatch, "pilot", renew=True)
    new_pem = (folder / "server.crt").read_bytes()
    _install_files(folder, stack.tls_dir)
    expected = _fingerprint(new_pem.split(b"-----END CERTIFICATE-----")[0] + b"-----END CERTIFICATE-----\n")
    assert expected not in before.values()

    stack.compose("restart", "proxy")
    _wait(lambda: _served_fingerprint(stack.ports["admin"]) == expected, 120, "the new certificate on the panel port")
    for name in ("client", "worker", "admin"):
        assert _served_fingerprint(stack.ports[name]) == expected
        assert _served_fingerprint(stack.ports[name]) != before[name]
    status, _ = _https_get(stack, stack.ports["admin"])  # still verifies against the same Platform_CA
    assert status < 600
