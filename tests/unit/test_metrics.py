"""The ``/metrics`` route and its Prometheus text."""

from __future__ import annotations

import asyncio

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from server.app import route_class
from server.errors import error_response
from server.observability import metrics as m


class FakeSource:
    async def snapshot(self) -> m.Snapshot:
        return m.Snapshot(
            queue={"llama3": 3, 'we"ird\nmodel': 1},
            workers={"online": 2},
            wait={"llama3": m.Histogram([0, 1, 2, 2, 2, 2, 2, 2, 2, 2, 2], 2, 1.5)},
            run={},
            job_errors={"worker_lost": 4},
            http_errors=m.http_error_counts(),
        )


def deny() -> str:
    raise HTTPException(403, detail={"code": "forbidden", "message": "Administrator access required."})


def client(dependency=lambda: "admin") -> TestClient:
    app = FastAPI()
    app.include_router(m.build_router(FakeSource(), admin_dependency=dependency))
    return TestClient(app)


def test_render_lists_every_worker_state_and_escapes_labels():
    text = m.render(asyncio.run(FakeSource().snapshot()))
    assert 'pleiades_queue_jobs{model="llama3"} 3' in text
    assert 'pleiades_queue_jobs{model="we\\"ird\\nmodel"} 1' in text
    for state, count in (("online", 2), ("offline", 0), ("paused", 0), ("revoked", 0)):
        assert f'pleiades_workers{{state="{state}"}} {count}' in text
    assert 'pleiades_job_errors_total{code="worker_lost"} 4' in text
    assert 'pleiades_job_wait_seconds_bucket{model="llama3",le="+Inf"} 2' in text
    assert 'pleiades_job_wait_seconds_sum{model="llama3"} 1.5' in text
    assert "# TYPE pleiades_job_run_seconds histogram" in text


def test_route_serves_prometheus_text_to_an_administrator():
    response = client().get("/metrics")
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/plain; version=0.0.4")
    assert "# TYPE pleiades_queue_jobs gauge" in response.text


def test_route_refuses_a_non_administrator():
    assert client(deny).get("/metrics").status_code == 403


def test_error_responses_are_counted_by_code():
    m.reset_errors()
    error_response("quota_exceeded", "x", chat=True)
    error_response("quota_exceeded", "x", chat=False)
    assert m.http_error_counts() == {"quota_exceeded": 2}
    assert 'pleiades_http_errors_total{code="quota_exceeded"} 2' in client().get("/metrics").text
    m.reset_errors()


@pytest.mark.parametrize("method", ["GET", "HEAD"])
def test_metrics_is_an_admin_route(method):
    assert route_class("/metrics", method) == "admin"


def _write_cert(path, days):
    import datetime as dt

    from cryptography import x509
    from cryptography.hazmat.primitives import hashes, serialization
    from cryptography.hazmat.primitives.asymmetric import ec
    from cryptography.x509.oid import NameOID

    key = ec.generate_private_key(ec.SECP256R1())
    name = x509.Name([x509.NameAttribute(NameOID.COMMON_NAME, "server")])
    now = dt.datetime.now(dt.timezone.utc)
    cert = (
        x509.CertificateBuilder()
        .subject_name(name)
        .issuer_name(name)
        .public_key(key.public_key())
        .serial_number(x509.random_serial_number())
        .not_valid_before(now - dt.timedelta(days=1))
        .not_valid_after(now + dt.timedelta(days=days, hours=1))
        .sign(key, hashes.SHA256())
    )
    path.write_bytes(cert.public_bytes(serialization.Encoding.PEM))


def _health_client(certificate):
    app = FastAPI()
    app.include_router(m.build_router(FakeSource(), admin_dependency=lambda: "admin", certificate=certificate))
    return TestClient(app)


def test_health_reports_certificate_expiry_and_warns_within_30_days(tmp_path):
    path = tmp_path / "server.crt"
    _write_cert(path, 10)
    body = _health_client(m.CertificateHealth(path)).get("/pleiades/admin/health").json()
    assert body["certificate"]["days_left"] == 10
    assert body["certificate"]["warn"] is True
    assert body["certificate"]["expires_at"]


def test_health_does_not_warn_for_a_distant_expiry(tmp_path):
    path = tmp_path / "server.crt"
    _write_cert(path, 200)
    assert _health_client(m.CertificateHealth(path)).get("/pleiades/admin/health").json()["certificate"]["warn"] is False


def test_health_certificate_is_null_without_a_certificate_file(tmp_path):
    body = _health_client(m.CertificateHealth(tmp_path / "missing.crt")).get("/pleiades/admin/health").json()
    assert body == {"certificate": None}


def test_expiry_warning_is_logged_once_per_day(tmp_path, caplog):
    import datetime as dt

    path = tmp_path / "server.crt"
    _write_cert(path, 5)
    clock = {"now": dt.datetime.now(dt.timezone.utc).replace(hour=1)}
    health = m.CertificateHealth(path, clock=lambda: clock["now"])
    with caplog.at_level("WARNING", logger=m.logger.name):
        health.report()
        health.report()
        clock["now"] += dt.timedelta(days=1)
        health.report()
    assert len([r for r in caplog.records if "certificate expires" in r.getMessage()]) == 2


def test_health_refuses_a_non_administrator(tmp_path):
    app = FastAPI()
    app.include_router(m.build_router(FakeSource(), admin_dependency=deny, certificate=m.CertificateHealth(tmp_path / "x")))
    assert TestClient(app).get("/pleiades/admin/health").status_code == 403
