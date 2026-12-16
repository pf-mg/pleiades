"""Worker over verified TLS against a local test server with certificates generated at run time.

Covers: ``ws://``/``http://`` refused off loopback, ``wss://`` verified with
``trust-bundle.pem``, backoff after ``PLEIADES_TLS_FAILURES`` certificate errors, and no token before the
verified handshake.
"""

import asyncio
import datetime as dt
import ipaddress
import logging
import ssl

import pytest
from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID
from websockets.asyncio.server import serve

from cli import agent as agent_module
from cli.agent import Agent, FatalError, RuntimeSettings
from cli.tls import TRUST_BUNDLE_FILE

TOKEN = "pld_wk_" + "s3cr3t" * 4


@pytest.fixture(autouse=True)
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("PLEIADES_WORKER_HOME", str(tmp_path / "state"))
    (tmp_path / "state").mkdir()
    for name in ("HTTPS_PROXY", "https_proxy", "HTTP_PROXY", "http_proxy", "ALL_PROXY", "all_proxy"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(agent_module, "server_proxy_url", lambda url: None)
    # No local runtime and no hardware probing: the tests only look at the connection.
    monkeypatch.setattr(agent_module, "collect_hardware", lambda: {})


def _name(common_name):
    return x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, common_name)])


def _pem(cert):
    return cert.public_bytes(serialization.Encoding.PEM)


def make_ca(common_name="Test CA"):
    key = ec.generate_private_key(ec.SECP256R1())
    now = dt.datetime.now(dt.timezone.utc)
    cert = (
        x509.CertificateBuilder()
        .subject_name(_name(common_name))
        .issuer_name(_name(common_name))
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(minutes=5))
        .not_valid_after(now + dt.timedelta(days=1))
        .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
        .add_extension(x509.SubjectKeyIdentifier.from_public_key(key.public_key()), critical=False)
        .add_extension(x509.KeyUsage(False, False, False, False, False, True, True, False, False), critical=True)
        .sign(key, hashes.SHA256())
    )
    return key, cert


def make_server_context(tmp_path, ca_key, ca_cert, label):
    key = ec.generate_private_key(ec.SECP256R1())
    now = dt.datetime.now(dt.timezone.utc)
    cert = (
        x509.CertificateBuilder()
        .subject_name(_name("localhost"))
        .issuer_name(ca_cert.subject)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(minutes=5))
        .not_valid_after(now + dt.timedelta(days=1))
        .add_extension(
            x509.SubjectAlternativeName([x509.DNSName("localhost"), x509.IPAddress(ipaddress.ip_address("127.0.0.1"))]),
            critical=False,
        )
        .add_extension(x509.ExtendedKeyUsage([x509.oid.ExtendedKeyUsageOID.SERVER_AUTH]), critical=False)
        .add_extension(x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()), critical=False)
        .sign(ca_key, hashes.SHA256())
    )
    cert_file, key_file = tmp_path / f"{label}.crt", tmp_path / f"{label}.key"
    cert_file.write_bytes(_pem(cert))
    key_file.write_bytes(
        key.private_bytes(serialization.Encoding.PEM, serialization.PrivateFormat.PKCS8, serialization.NoEncryption())
    )
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(str(cert_file), str(key_file))
    return context


def install_bundle(ca_cert):
    from cli import state

    (state.state_dir() / TRUST_BUNDLE_FILE).write_bytes(_pem(ca_cert))


def make_agent(url):
    return Agent(url, TOKEN, "box", RuntimeSettings())


# --
@pytest.mark.parametrize("url", ["ws://gateway.example.com:4001", "http://gateway.example.com:4001", "http://192.0.2.5:4001"])
def test_clear_text_url_to_a_non_loopback_host_is_refused_naming_the_setting(url):
    with pytest.raises(FatalError) as error:
        make_agent(url)
    assert "PLEIADES_SERVER_URL" in str(error.value)
    assert "https://" in str(error.value)


@pytest.mark.parametrize("url", ["http://127.0.0.1:4001", "ws://localhost:4001", "http://[::1]:4001", "https://gateway.example.com:4001"])
def test_loopback_clear_text_and_https_urls_are_accepted(url):
    assert make_agent(url).url.startswith(("ws://", "wss://"))


# --
def test_wss_is_verified_with_the_trust_bundle_and_the_token_is_sent_after_the_handshake(tmp_path):
    ca_key, ca_cert = make_ca()
    context = make_server_context(tmp_path, ca_key, ca_cert, "good")
    install_bundle(ca_cert)

    async def scenario():
        seen = {}
        hello = asyncio.Event()

        async def handler(ws):
            seen["auth"] = ws.request.headers.get("Authorization")
            seen["hello"] = await ws.recv()
            hello.set()
            await ws.wait_closed()

        async with serve(handler, "127.0.0.1", 0, ssl=context) as server:
            port = server.sockets[0].getsockname()[1]
            agent = make_agent(f"https://127.0.0.1:{port}")
            task = asyncio.create_task(agent.run())
            try:
                await asyncio.wait_for(hello.wait(), 20)
            finally:
                agent.stop.set()
                await asyncio.wait_for(task, 20)
        return seen

    seen = asyncio.run(scenario())
    assert seen["auth"] == f"Bearer {TOKEN}"
    assert '"type": "hello"' in seen["hello"]


# --
class UntrustedServer:
    """A TLS server whose certificate the worker does not trust. Records handshakes and any bytes received."""

    def __init__(self, context):
        self.context = context
        self.connections = 0
        self.received = bytearray()
        self.handshakes = 0

    async def _handle(self, reader, writer):
        self.handshakes += 1
        try:
            self.received.extend(await reader.read(65536))
        except (ConnectionError, ssl.SSLError):
            pass
        finally:
            writer.close()

    async def __aenter__(self):
        self.server = await asyncio.start_server(self._handle, "127.0.0.1", 0, ssl=self.context)
        self.port = self.server.sockets[0].getsockname()[1]
        return self

    async def __aexit__(self, *exc):
        self.server.close()
        await self.server.wait_closed()


def test_certificate_failure_sends_no_token_and_backs_off_after_the_configured_limit(tmp_path, monkeypatch, caplog):
    trusted_key, trusted_ca = make_ca("Trusted CA")
    other_key, other_ca = make_ca("Other CA")
    install_bundle(trusted_ca)  # the server below is signed by a CA that is not in the bundle
    context = make_server_context(tmp_path, other_key, other_ca, "untrusted")
    monkeypatch.setenv("PLEIADES_TLS_FAILURES", "2")
    monkeypatch.setattr(agent_module, "MIN_BACKOFF", 0.01)
    monkeypatch.setattr(agent_module, "MAX_BACKOFF", 0.02)
    monkeypatch.setattr(agent_module, "TLS_FAILURE_WAIT_SECONDS", 3600.0)
    caplog.set_level(logging.INFO, logger="pleiades.worker")

    async def scenario():
        async with UntrustedServer(context) as server:
            agent = make_agent(f"https://127.0.0.1:{server.port}")
            task = asyncio.create_task(agent.run())
            try:
                for _ in range(400):
                    if any("consecutive certificate failures" in r.getMessage() for r in caplog.records):
                        break
                    await asyncio.sleep(0.05)
                else:
                    pytest.fail("the worker never reached the certificate failure limit")
                await asyncio.sleep(0.3)  # in the long wait: no further attempt is made
                attempts = agent._tls_failures
                status = agent._last_error
            finally:
                agent.stop.set()
                await asyncio.wait_for(task, 20)
            return bytes(server.received), attempts, status

    received, failures, last_error = asyncio.run(scenario())
    assert failures == 2
    assert last_error == "certificate_not_verified"
    assert received == b""  # no HTTP upgrade request, so no Authorization header, ever reached the server
    assert TOKEN.encode() not in received
    log = "\n".join(r.getMessage() for r in caplog.records)
    assert "token was not sent" in log
    assert "2 consecutive certificate failures" in log
    assert "reconnecting in 600.0" not in log and "reconnecting in 3600.0 s" in log
    assert TOKEN not in log


def test_without_a_trust_bundle_a_private_ca_server_is_refused(tmp_path, monkeypatch):
    ca_key, ca_cert = make_ca()
    context = make_server_context(tmp_path, ca_key, ca_cert, "private")  # no bundle installed
    monkeypatch.setattr(agent_module, "MIN_BACKOFF", 0.01)
    monkeypatch.setattr(agent_module, "MAX_BACKOFF", 0.02)

    async def scenario():
        async with UntrustedServer(context) as server:
            agent = make_agent(f"https://127.0.0.1:{server.port}")
            task = asyncio.create_task(agent.run())
            try:
                for _ in range(200):
                    if agent._tls_failures:
                        break
                    await asyncio.sleep(0.05)
            finally:
                agent.stop.set()
                await asyncio.wait_for(task, 20)
            return bytes(server.received), agent._tls_failures

    received, failures = asyncio.run(scenario())
    assert failures >= 1
    assert received == b""
