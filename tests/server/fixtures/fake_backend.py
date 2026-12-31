"""Fake OpenAI-compatible backend for server tests.

Runs in a background thread on 127.0.0.1 (ephemeral port). Endpoints:

- ``GET  /v1/models``
- ``POST /v1/chat/completions`` (JSON or SSE when ``stream`` is true; optional
  ``reasoning`` field/deltas)
- ``POST /v1/audio/transcriptions`` (multipart/form-data)

Behaviour switches (set on the instance, any time):

- ``rate_limit``: answer 429 with ``Retry-After`` on completions/transcriptions.
- ``delay``: seconds to sleep before answering (to trigger client timeouts).
- ``reasoning``: include reasoning text in responses.
- ``fail_status``: answer this HTTP status instead of normal behaviour.
- ``transcript_extra``: extra fields in the transcription answer (``duration``, ``segments``).

TLS: ``tls="good"`` serves a certificate signed by an ephemeral CA (``ca_pem``
trusts it); ``tls="bad"`` serves an expired self-signed certificate for another
host name, so verification must fail. All key material is generated at start
time inside a temporary directory and removed on ``stop()``.
"""

from __future__ import annotations

import datetime
import ipaddress
import json
import shutil
import ssl
import tempfile
import threading
import time
from email.parser import BytesParser
from email.policy import default as _email_policy
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

MODEL_IDS = ("fake-chat", "fake-reasoner", "fake-whisper")


def _write_cert(directory: Path, name: str, *, good: bool) -> tuple[Path, Path, Path | None]:
    """Generate a key/cert pair. Returns (cert, key, ca_cert-or-None)."""
    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID

    now = datetime.datetime.now(datetime.timezone.utc)

    def _name(cn: str) -> x509.Name:
        return x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, cn)])

    def _pem_key(key) -> bytes:
        return key.private_bytes(
            serialization.Encoding.PEM,
            serialization.PrivateFormat.PKCS8,
            serialization.NoEncryption(),
        )

    leaf_key = ec.generate_private_key(ec.SECP256R1())
    if good:
        ca_key = ec.generate_private_key(ec.SECP256R1())
        ca_cert = (
            x509.CertificateBuilder()
            .subject_name(_name("fake-backend-ca.test"))
            .issuer_name(_name("fake-backend-ca.test"))
            .public_key(ca_key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(days=1))
            .not_valid_after(now + datetime.timedelta(days=1))
            .add_extension(x509.BasicConstraints(ca=True, path_length=None), critical=True)
            .add_extension(
                x509.SubjectKeyIdentifier.from_public_key(ca_key.public_key()), critical=False
            )
            .add_extension(
                x509.KeyUsage(
                    digital_signature=True, content_commitment=False, key_encipherment=False,
                    data_encipherment=False, key_agreement=False, key_cert_sign=True,
                    crl_sign=True, encipher_only=False, decipher_only=False,
                ),
                critical=True,
            )
            .sign(ca_key, hashes.SHA256())
        )
        leaf = (
            x509.CertificateBuilder()
            .subject_name(_name("127.0.0.1"))
            .issuer_name(ca_cert.subject)
            .public_key(leaf_key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(days=1))
            .not_valid_after(now + datetime.timedelta(days=1))
            .add_extension(
                x509.SubjectAlternativeName(
                    [
                        x509.IPAddress(ipaddress.ip_address("127.0.0.1")),
                        x509.DNSName("localhost"),
                    ]
                ),
                critical=False,
            )
            .add_extension(
                x509.AuthorityKeyIdentifier.from_issuer_public_key(ca_key.public_key()),
                critical=False,
            )
            .sign(ca_key, hashes.SHA256())
        )
        ca_path = directory / "ca.pem"
        ca_path.write_bytes(ca_cert.public_bytes(serialization.Encoding.PEM))
    else:
        # Expired, self-signed, wrong host name.
        leaf = (
            x509.CertificateBuilder()
            .subject_name(_name("wrong-host.test"))
            .issuer_name(_name("wrong-host.test"))
            .public_key(leaf_key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(now - datetime.timedelta(days=30))
            .not_valid_after(now - datetime.timedelta(days=1))
            .add_extension(
                x509.SubjectAlternativeName([x509.DNSName("wrong-host.test")]), critical=False
            )
            .sign(leaf_key, hashes.SHA256())
        )
        ca_path = None

    cert_path = directory / f"{name}.crt"
    key_path = directory / f"{name}.key"
    cert_path.write_bytes(leaf.public_bytes(serialization.Encoding.PEM))
    key_path.write_bytes(_pem_key(leaf_key))
    return cert_path, key_path, ca_path


class _Handler(BaseHTTPRequestHandler):
    protocol_version = "HTTP/1.1"
    server: "_Server"

    def log_message(self, *args) -> None:  # silence
        pass

    # -- helpers ---------------------------------------------------------
    def _send_json(self, status: int, payload: dict, headers: dict | None = None) -> None:
        body = json.dumps(payload).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        for k, v in (headers or {}).items():
            self.send_header(k, v)
        self.end_headers()
        self.wfile.write(body)

    def _read_body(self) -> bytes:
        length = int(self.headers.get("Content-Length") or 0)
        return self.rfile.read(length) if length else b""

    def _common(self) -> bool:
        """Apply delay/fail/429. Returns True when the request was answered."""
        backend = self.server.backend
        if backend.delay:
            time.sleep(backend.delay)
        if backend.rate_limit:
            self._send_json(
                429,
                {"error": {"message": "rate limited", "type": "rate_limit_error"}},
                {"Retry-After": "7"},
            )
            return True
        if backend.fail_status:
            self._send_json(backend.fail_status, {"error": {"message": "forced failure"}})
            return True
        return False

    # -- routes ----------------------------------------------------------
    def do_GET(self) -> None:
        backend = self.server.backend
        backend.requests.append({"method": "GET", "path": self.path})
        if self.path.rstrip("/") in ("/v1/models", "/models"):
            if backend.delay:
                time.sleep(backend.delay)
            self._send_json(
                200,
                {
                    "object": "list",
                    "data": [{"id": m, "object": "model", "owned_by": "fake"} for m in MODEL_IDS],
                },
            )
        else:
            self._send_json(404, {"error": {"message": "not found"}})

    def do_POST(self) -> None:
        backend = self.server.backend
        body = self._read_body()
        path = self.path.split("?")[0].rstrip("/")
        record = {
            "method": "POST",
            "path": path,
            "headers": {k.lower(): v for k, v in self.headers.items()},
            "body": body,
        }
        backend.requests.append(record)
        if path.endswith("/chat/completions"):
            self._chat(body)
        elif path.endswith("/audio/transcriptions"):
            self._transcribe(body, record)
        else:
            self._send_json(404, {"error": {"message": "not found"}})

    def _chat(self, body: bytes) -> None:
        if self._common():
            return
        try:
            req = json.loads(body or b"{}")
        except ValueError:
            self._send_json(400, {"error": {"message": "invalid json"}})
            return
        model = req.get("model", "fake-chat")
        reasoning = "thinking..." if self.server.backend.reasoning else None
        if not req.get("stream"):
            message = {"role": "assistant", "content": "hello"}
            if reasoning:
                message["reasoning"] = reasoning
            self._send_json(
                200,
                {
                    "id": "chatcmpl-fake",
                    "object": "chat.completion",
                    "model": model,
                    "choices": [{"index": 0, "message": message, "finish_reason": "stop"}],
                    "usage": {"prompt_tokens": 3, "completion_tokens": 2, "total_tokens": 5},
                },
            )
            return
        chunks: list[dict] = []
        if reasoning:
            chunks.append({"reasoning": reasoning})
        chunks += [{"content": "hel"}, {"content": "lo"}]
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Transfer-Encoding", "chunked")
        self.end_headers()

        def emit(data: str) -> None:
            raw = f"data: {data}\n\n".encode()
            self.wfile.write(f"{len(raw):x}\r\n".encode() + raw + b"\r\n")
            self.wfile.flush()

        for delta in chunks:
            emit(
                json.dumps(
                    {
                        "id": "chatcmpl-fake",
                        "object": "chat.completion.chunk",
                        "model": model,
                        "choices": [{"index": 0, "delta": delta, "finish_reason": None}],
                    }
                )
            )
        emit(
            json.dumps(
                {
                    "id": "chatcmpl-fake",
                    "object": "chat.completion.chunk",
                    "model": model,
                    "choices": [{"index": 0, "delta": {}, "finish_reason": "stop"}],
                    "usage": {"prompt_tokens": 3, "completion_tokens": 2, "total_tokens": 5},
                }
            )
        )
        emit("[DONE]")
        self.wfile.write(b"0\r\n\r\n")
        self.wfile.flush()

    def _transcribe(self, body: bytes, record: dict) -> None:
        if self._common():
            return
        ctype = self.headers.get("Content-Type", "")
        if not ctype.lower().startswith("multipart/form-data"):
            self._send_json(400, {"error": {"message": "multipart/form-data required"}})
            return
        msg = BytesParser(policy=_email_policy).parsebytes(
            b"Content-Type: " + ctype.encode() + b"\r\n\r\n" + body
        )
        fields: dict[str, str] = {}
        file_info: dict | None = None
        for part in msg.iter_parts():
            name = part.get_param("name", header="content-disposition")
            filename = part.get_filename()
            payload = part.get_payload(decode=True) or b""
            if filename is not None:
                file_info = {"name": name, "filename": filename, "size": len(payload)}
            elif name:
                fields[name] = payload.decode("utf-8", "replace")
        record["multipart"] = {"fields": fields, "file": file_info}
        if file_info is None:
            self._send_json(400, {"error": {"message": "file part required"}})
            return
        self._send_json(200, {"text": "fake transcript", **self.server.backend.transcript_extra})


class _Server(ThreadingHTTPServer):
    daemon_threads = True
    backend: "FakeBackend"


class FakeBackend:
    def __init__(self, tls: str | None = None) -> None:
        if tls not in (None, "good", "bad"):
            raise ValueError("tls must be None, 'good' or 'bad'")
        self.tls = tls
        self.rate_limit = False
        self.delay = 0.0
        self.reasoning = False
        self.fail_status = 0
        self.transcript_extra: dict = {}  # merged into the transcription answer, e.g. ``duration``
        self.requests: list[dict] = []
        self.ca_pem: Path | None = None
        self._tmp: Path | None = None
        self._server: _Server | None = None
        self._thread: threading.Thread | None = None

    @property
    def base_url(self) -> str:
        assert self._server is not None, "backend not started"
        scheme = "https" if self.tls else "http"
        return f"{scheme}://127.0.0.1:{self._server.server_address[1]}/v1"

    def start(self) -> "FakeBackend":
        server = _Server(("127.0.0.1", 0), _Handler)
        server.backend = self
        if self.tls:
            self._tmp = Path(tempfile.mkdtemp(prefix="fake-backend-"))
            cert, key, ca = _write_cert(self._tmp, "server", good=self.tls == "good")
            self.ca_pem = ca
            ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
            ctx.load_cert_chain(str(cert), str(key))
            server.socket = ctx.wrap_socket(server.socket, server_side=True)
        self._server = server
        self._thread = threading.Thread(target=server.serve_forever, daemon=True)
        self._thread.start()
        return self

    def stop(self) -> None:
        if self._server is not None:
            self._server.shutdown()
            self._server.server_close()
            self._server = None
        if self._thread is not None:
            self._thread.join(timeout=5)
            self._thread = None
        if self._tmp is not None:
            shutil.rmtree(self._tmp, ignore_errors=True)
            self._tmp = None

    def __enter__(self) -> "FakeBackend":
        return self.start()

    def __exit__(self, *exc) -> None:
        self.stop()
