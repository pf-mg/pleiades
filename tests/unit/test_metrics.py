"""The ``/metrics`` route and its Prometheus text (Requirement 20)."""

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
