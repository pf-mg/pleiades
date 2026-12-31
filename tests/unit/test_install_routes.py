"""Routes GET /install.sh and GET /install.ps1 (worker listener) of server/workers/install.py.

"""
from __future__ import annotations

import datetime as dt

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import ec
from cryptography.x509.oid import NameOID
from fastapi import FastAPI
from fastapi.testclient import TestClient

from server.app import WORKER, route_class
from server.workers.install import INSTALL_DIR, build_router, ca_fingerprint, spki_pin


def _cert(common_name: str) -> bytes:
    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, common_name)])
    now = dt.datetime.now(dt.timezone.utc)
    cert = (
        x509.CertificateBuilder().subject_name(name).issuer_name(name).public_key(key.public_key())
        .serial_number(x509.random_serial_number()).not_valid_before(now - dt.timedelta(days=1))
        .not_valid_after(now + dt.timedelta(days=30)).sign(key, hashes.SHA256())
    )
    return cert.public_bytes(serialization.Encoding.PEM)


def _client(tmp_path, url: str) -> tuple[TestClient, str, str]:
    ca, server = _cert("Example CA"), _cert("example.test")
    (tmp_path / "platform-ca.crt").write_bytes(ca)
    (tmp_path / "server.crt").write_bytes(server)
    app = FastAPI()
    app.include_router(build_router(tls_dir=tmp_path, admin_dependency=lambda: "admin", env={"PLEIADES_WORKER_PUBLIC_URL": url}))
    return TestClient(app), ca_fingerprint(ca), spki_pin(server)


def test_install_routes_are_worker_routes():
    for path in ("/install.sh", "/install.ps1"):
        assert route_class(path, "GET") == WORKER


def test_install_sh_carries_the_injected_values(tmp_path):
    client, fingerprint, pin = _client(tmp_path, "https://example.test:4001")
    response = client.get("/install.sh")
    assert response.status_code == 200
    assert f"INJECTED_SERVER='https://example.test:4001'" in response.text
    assert f"INJECTED_CA_FINGERPRINT='{fingerprint}'" in response.text
    assert f"INJECTED_SERVER_PIN='{pin}'" in response.text
    assert "'{{" not in response.text


def test_install_ps1_carries_the_injected_values(tmp_path):
    client, fingerprint, pin = _client(tmp_path, "https://192.0.2.10:4001/")
    response = client.get("/install.ps1")
    assert response.status_code == 200
    assert "[string] $Server = 'https://192.0.2.10:4001'," in response.text
    assert f"$CaFingerprint = '{fingerprint}'," in response.text
    assert f"$ServerPin = '{pin}'" in response.text


def test_empty_public_url_answers_404_with_a_message(tmp_path):
    client, _, _ = _client(tmp_path, "")
    for path in ("/install.sh", "/install.ps1"):
        response = client.get(path)
        assert response.status_code == 404
        assert "PLEIADES_WORKER_PUBLIC_URL" in response.text


def test_clear_text_public_url_answers_503(tmp_path):
    client, _, _ = _client(tmp_path, "http://192.0.2.10:4001")
    response = client.get("/install.sh")
    assert response.status_code == 503
    assert "https" in response.text


def test_missing_certificate_files_answer_404(tmp_path):
    app = FastAPI()
    app.include_router(build_router(tls_dir=tmp_path, admin_dependency=lambda: "admin", env={"PLEIADES_WORKER_PUBLIC_URL": "https://example.test"}))
    assert TestClient(app).get("/install.sh").status_code == 404


# --- Worker_Bundle routes ---

import json


def _bundle_client(tmp_path, with_manifest=True):
    bundles = tmp_path / "bundles"
    bundles.mkdir()
    (bundles / "pleiades-worker-1-linux-x64.tar.gz").write_bytes(b"linux-bytes")
    (bundles / "pleiades-worker-1-windows-x64.zip").write_bytes(b"win-bytes")
    (bundles / "secret.txt").write_text("not listed")
    if with_manifest:
        manifest = {"version": "1", "bundles": [
            {"file": "pleiades-worker-1-linux-x64.tar.gz", "sha256": "0" * 64, "size": 11},
            {"file": "pleiades-worker-1-windows-x64.zip", "sha256": "1" * 64, "size": 9},
        ]}
        (bundles / "manifest.json").write_text(json.dumps(manifest))
    app = FastAPI()
    app.include_router(build_router(tls_dir=tmp_path, admin_dependency=lambda: "admin", env={"PLEIADES_WORKER_BUNDLES_DIR": str(bundles)}))
    return TestClient(app)


def test_bundle_routes_are_worker_routes():
    for path in ("/worker-bundles/manifest.json", "/worker-bundles/pleiades-worker-1-linux-x64.tar.gz"):
        assert route_class(path, "GET") == WORKER
        assert route_class(path, "HEAD") == WORKER
        assert route_class(path, "POST") != WORKER
    assert route_class("/worker-bundles/", "GET") != WORKER


def test_manifest_is_served(tmp_path):
    response = _bundle_client(tmp_path).get("/worker-bundles/manifest.json")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("application/json")
    assert response.headers["cache-control"] == "no-cache"
    assert response.json()["version"] == "1"


def test_listed_files_are_served_with_content_type(tmp_path):
    client = _bundle_client(tmp_path)
    linux = client.get("/worker-bundles/pleiades-worker-1-linux-x64.tar.gz")
    win = client.get("/worker-bundles/pleiades-worker-1-windows-x64.zip")
    assert (linux.status_code, linux.content, linux.headers["content-type"]) == (200, b"linux-bytes", "application/gzip")
    assert (win.status_code, win.content, win.headers["content-type"]) == (200, b"win-bytes", "application/zip")


def test_unlisted_file_answers_404(tmp_path):
    client = _bundle_client(tmp_path)
    assert client.get("/worker-bundles/secret.txt").status_code == 404
    assert client.get("/worker-bundles/missing.zip").status_code == 404


def test_path_traversal_is_refused(tmp_path):
    client = _bundle_client(tmp_path)
    for path in (
        "/worker-bundles/../platform-ca.crt",
        "/worker-bundles/%2e%2e/platform-ca.crt",
        "/worker-bundles/..%2fplatform-ca.crt",
        "/worker-bundles/..%5csecret.txt",
        "/worker-bundles/pleiades-worker-1-windows-x64.zip/../secret.txt",
    ):
        assert client.get(path).status_code in (400, 404), path


def test_missing_manifest_answers_503(tmp_path):
    client = _bundle_client(tmp_path, with_manifest=False)
    for path in ("/worker-bundles/manifest.json", "/worker-bundles/pleiades-worker-1-windows-x64.zip"):
        response = client.get(path)
        assert response.status_code == 503
        assert "bundles_unavailable" in response.text


def test_manifest_lists_installers_with_hash_of_served_bytes(tmp_path):
    import hashlib
    import json

    bundles = tmp_path / "bundles"
    bundles.mkdir()
    (bundles / "manifest.json").write_text(json.dumps({"version": "1.0.0", "bundles": []}), "utf-8")
    ca, server = _cert("Example CA"), _cert("example.test")
    (tmp_path / "platform-ca.crt").write_bytes(ca)
    (tmp_path / "server.crt").write_bytes(server)
    app = FastAPI()
    app.include_router(build_router(tls_dir=tmp_path, admin_dependency=lambda: "admin", env={
        "PLEIADES_WORKER_PUBLIC_URL": "https://example.test:4001",
        "PLEIADES_WORKER_BUNDLES_DIR": str(bundles),
    }))
    client = TestClient(app)
    manifest = client.get("/worker-bundles/manifest.json").json()
    assert manifest["version"] == "1.0.0"
    assert [i["file"] for i in manifest["installers"]] == ["install.ps1", "install.sh"]
    for entry in manifest["installers"]:
        body = client.get("/" + entry["file"]).content
        assert entry["sha256"] == hashlib.sha256(body).hexdigest()
        assert entry["size"] == len(body)


def test_manifest_has_no_installers_without_public_url(tmp_path):
    import json

    bundles = tmp_path / "bundles"
    bundles.mkdir()
    (bundles / "manifest.json").write_text(json.dumps({"version": "1.0.0", "bundles": []}), "utf-8")
    app = FastAPI()
    app.include_router(build_router(tls_dir=tmp_path, admin_dependency=lambda: "admin", env={
        "PLEIADES_WORKER_BUNDLES_DIR": str(bundles),
    }))
    assert "installers" not in TestClient(app).get("/worker-bundles/manifest.json").json()
