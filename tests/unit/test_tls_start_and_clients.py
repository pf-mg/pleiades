"""Start checks (``server/boot.py``) and verified clients (``key_status.py``, ``sso.py``) against a local TLS server.

Certificates are generated at run time; the server certificate is signed by a
private CA that is never a system root, so success depends on the Trust_Bundle alone.
"""

from __future__ import annotations

import json
import logging
import ssl
import threading
from datetime import datetime, timedelta, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import httpx
import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import ExtendedKeyUsageOID, NameOID
from fastapi import FastAPI

from server import boot
from server.auth.key_status import AuthError, KeyStatusClient
from server.auth.sso import SsoConfig, SsoService, build_router

SECRET_KEY = "pleiades-secret-key-do-not-log"
_NOW = datetime.now(timezone.utc)


# --- start checks ---------------------------------------------------------------------------


def test_clear_text_listeners_on_a_network_bind_are_reported():
    env = {"PLEIADES_BIND": "0.0.0.0", "PLEIADES_TLS": "off", "PLEIADES_ADMIN_TLS": "files"}
    assert boot.tls_start_problems(env) == ["PLEIADES_TLS"]


def test_clear_text_urls_of_other_hosts_are_reported():
    env = {
        "PLEIADES_ROCKET_WEB_URL": "http://rocket.example.com",
        "PLEIADES_SSO_ISSUER": "http://sso.example.com/realm",
    }
    assert boot.tls_start_problems(env) == ["PLEIADES_ROCKET_WEB_URL", "PLEIADES_SSO_ISSUER"]


def test_loopback_https_and_unset_settings_are_not_problems():
    assert boot.tls_start_problems({}) == []
    assert boot.tls_start_problems({"PLEIADES_BIND": "127.0.0.1", "PLEIADES_TLS": "off"}) == []
    env = {
        "PLEIADES_BIND": "0.0.0.0",
        "PLEIADES_ROCKET_WEB_URL": "https://rocket.example.com",
        "PLEIADES_SSO_ISSUER": "http://localhost:8080/realm",
    }
    assert boot.tls_start_problems(env) == []


def test_main_exits_with_2_and_names_the_settings(monkeypatch, caplog):
    monkeypatch.setenv("PLEIADES_BIND", "0.0.0.0")
    monkeypatch.setenv("PLEIADES_TLS", "off")
    monkeypatch.setenv("PLEIADES_ADMIN_TLS", "off")
    monkeypatch.setenv("PLEIADES_ROCKET_WEB_URL", "http://rocket.example.com")
    with caplog.at_level(logging.ERROR, logger="pleiades.boot"):
        assert boot.main() == 2
    assert "PLEIADES_TLS" in caplog.text
    assert "PLEIADES_ADMIN_TLS" in caplog.text
    assert "PLEIADES_ROCKET_WEB_URL" in caplog.text


# --- local TLS server -----------------------------------------------------------------------


def _name(common_name: str) -> x509.Name:
    return x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, common_name)])


def _make_ca(common_name: str):
    key = ec.generate_private_key(ec.SECP256R1())
    cert = (
        x509.CertificateBuilder()
        .subject_name(_name(common_name))
        .issuer_name(_name(common_name))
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


def _make_leaf(ca):
    ca_cert, ca_key = ca
    key = ec.generate_private_key(ec.SECP256R1())
    cert = (
        x509.CertificateBuilder()
        .subject_name(_name("localhost"))
        .issuer_name(ca_cert.subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(_NOW - timedelta(days=1))
        .not_valid_after(_NOW + timedelta(days=30))
        .add_extension(x509.BasicConstraints(ca=False, path_length=None), critical=True)
        .add_extension(x509.SubjectAlternativeName([x509.DNSName("localhost")]), critical=False)
        .add_extension(x509.ExtendedKeyUsage([ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
        .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_cert.public_key()), critical=False)
        .sign(ca_key, hashes.SHA256())
    )
    return cert, key


def _pem(cert) -> bytes:
    return cert.public_bytes(serialization.Encoding.PEM)


class _Server(ThreadingHTTPServer):
    daemon_threads = True

    def handle_error(self, request, client_address):  # handshake failures are expected here
        pass


@pytest.fixture
def tls_world(tmp_path, monkeypatch):
    """A TLS server on localhost signed by a private CA, plus a bundle that trusts it and one that does not."""
    for name in ("HTTP_PROXY", "HTTPS_PROXY", "ALL_PROXY", "http_proxy", "https_proxy", "all_proxy"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("NO_PROXY", "localhost,127.0.0.1")
    ca, other_ca = _make_ca("Test CA"), _make_ca("Other CA")
    leaf_cert, leaf_key = _make_leaf(ca)
    (tmp_path / "leaf.pem").write_bytes(
        _pem(leaf_cert)
        + leaf_key.private_bytes(
            serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption()
        )
    )
    good = tmp_path / "good-bundle.pem"
    good.write_bytes(_pem(ca[0]))
    bad = tmp_path / "bad-bundle.pem"
    bad.write_bytes(_pem(other_ca[0]))

    holder: dict = {}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def _send(self, status: int, body: dict) -> None:
            data = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

        def do_GET(self):
            if self.path == "/api/v1/rocket/key-status":
                self._send(200, {"email": "ana" "@" "example.com", "role": "user", "id": "0b0c9a52-3f0e-4a57-9d3e-5f5a1c1d2e3f"})
            elif self.path == "/.well-known/openid-configuration":
                self._send(
                    200,
                    {
                        "issuer": holder["issuer"],
                        "authorization_endpoint": holder["issuer"] + "/authorize",
                        "token_endpoint": holder["issuer"] + "/token",
                        "jwks_uri": holder["issuer"] + "/jwks",
                    },
                )
            else:
                self._send(404, {})

    server = _Server(("127.0.0.1", 0), Handler)
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(str(tmp_path / "leaf.pem"))
    server.socket = context.wrap_socket(server.socket, server_side=True)
    base = f"https://localhost:{server.server_address[1]}"
    holder["issuer"] = base
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield {"url": base, "good": good, "bad": bad}
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=10)


# --- key_status.py --------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_key_status_succeeds_when_the_bundle_trusts_the_server(tls_world, monkeypatch):
    monkeypatch.setenv("PLEIADES_TRUST_BUNDLE", str(tls_world["good"]))
    client = KeyStatusClient(tls_world["url"])
    try:
        identity = await client.validate(SECRET_KEY)
    finally:
        await client.aclose()
    assert identity.email == "ana" "@" "example.com"


@pytest.mark.asyncio
async def test_key_status_untrusted_certificate_is_unavailable_and_logs_host_and_reason_only(
    tls_world, monkeypatch, caplog
):
    monkeypatch.setenv("PLEIADES_TRUST_BUNDLE", str(tls_world["bad"]))
    client = KeyStatusClient(tls_world["url"])
    with caplog.at_level(logging.DEBUG):
        try:
            with pytest.raises(AuthError) as excinfo:
                await client.validate(SECRET_KEY)
        finally:
            await client.aclose()
    assert excinfo.value.code == "identity_unavailable"
    assert excinfo.value.status_code == 503
    lines = [r.getMessage() for r in caplog.records if "tls verification failed" in r.getMessage()]
    assert len(lines) == 1
    assert "host=localhost" in lines[0]
    assert "reason=" in lines[0] and lines[0].split("reason=", 1)[1].strip()
    assert SECRET_KEY not in caplog.text
    assert "/api/v1/rocket/key-status" not in caplog.text
    assert "Bearer" not in caplog.text


# --- sso.py ---------------------------------------------------------------------------------


def _sso_client(tls_world) -> httpx.AsyncClient:
    config = SsoConfig(
        issuer=tls_world["url"],
        client_id="client",
        client_secret="client-secret-do-not-log",
        admin_emails=frozenset({"ana" "@" "example.com"}),
    )

    async def issue(email, request):  # pragma: no cover - not reached in these tests
        raise AssertionError("no session expected")

    app = FastAPI()
    app.include_router(build_router(SsoService(config, issue)))
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://panel.test")


@pytest.mark.asyncio
async def test_sso_login_succeeds_when_the_bundle_trusts_the_provider(tls_world, monkeypatch):
    monkeypatch.setenv("PLEIADES_TRUST_BUNDLE", str(tls_world["good"]))
    async with _sso_client(tls_world) as client:
        response = await client.get("/pleiades/sso/login")
    assert response.status_code == 303
    assert response.headers["location"].startswith(tls_world["url"] + "/authorize")


@pytest.mark.asyncio
async def test_sso_untrusted_provider_is_unavailable_and_logs_host_and_reason_only(tls_world, monkeypatch, caplog):
    monkeypatch.setenv("PLEIADES_TRUST_BUNDLE", str(tls_world["bad"]))
    with caplog.at_level(logging.DEBUG):
        async with _sso_client(tls_world) as client:
            response = await client.get("/pleiades/sso/login")
    assert response.status_code == 502
    assert "unavailable" in response.text
    lines = [r.getMessage() for r in caplog.records if "tls verification failed" in r.getMessage()]
    assert len(lines) == 1
    assert "host=localhost" in lines[0]
    assert "reason=" in lines[0] and lines[0].split("reason=", 1)[1].strip()
    assert "client-secret-do-not-log" not in caplog.text
    assert "openid-configuration" not in caplog.text
