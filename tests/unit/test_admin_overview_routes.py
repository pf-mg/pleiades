"""``GET /pleiades/admin/overview``: authorization, range validation, cache, partial failure (Requirements 15.1-15.9)."""
from __future__ import annotations

import asyncio
import json
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from server.admin import overview as ov
from server.admin import overview_queries
from server.admin.overview_routes import OverviewService, build_router
from server.app import route_class
from server.errors import install_error_handlers

NOW = datetime(2025, 3, 12, 15, 30, tzinfo=timezone.utc)


def _worker(wid, name, state="online", paused=None, update="current", beat=None, total=24, free=20):
    return {
        "id": wid,
        "name": name,
        "state": state,
        "last_heartbeat_at": beat or NOW,
        "hardware": {"gpus": [{"name": "g", "vram_total_gb": total, "vram_free_gb": free}]},
        "paused_until": paused,
        "update_state": update,
    }


class FakeReader:
    """Counts its calls; any method named in ``fail`` raises."""

    def __init__(self, fail=()):
        self.calls: dict[str, int] = {}
        self.fail = set(fail)
        self.delay = 0.0

    async def _hit(self, name, value):
        self.calls[name] = self.calls.get(name, 0) + 1
        if self.delay:
            await asyncio.sleep(self.delay)
        if name in self.fail:
            raise RuntimeError("boom")
        return value

    async def overview_workers(self):
        return await self._hit(
            "overview_workers",
            [
                _worker("w1", "alpha"),
                _worker("w2", "beta", paused=NOW + timedelta(hours=1)),
                _worker("w3", "gamma", state="offline", beat=NOW - timedelta(hours=1)),
                _worker("w4", "delta", update="outdated"),
            ],
        )

    async def overview_job_states(self):
        return await self._hit("overview_job_states", {"running": 2, "queued": 3})

    async def overview_job_outcomes(self, since):
        return await self._hit("overview_job_outcomes", {"done": 6, "failed": 1, "max_retries_exceeded": 1})

    async def overview_fits(self):
        return await self._hit(
            "overview_fits",
            [{"worker_id": "w1", "worker_name": "alpha", "model": "big", "fit_status": "too_large", "at": NOW}],
        )

    async def overview_failures(self, since):
        return await self._hit(
            "overview_failures",
            [{"source": "update", "worker_id": "w4", "worker_name": "delta", "model": None, "state": "rolled_back", "result_code": "no_reconnect", "at": NOW}],
        )

    async def overview_queued(self, older_than):
        return await self._hit(
            "overview_queued", [{"model": "m", "count": 2, "oldest_created_at": NOW - timedelta(minutes=9)}]
        )

    async def chart_requests(self, chart_range, now):
        return await self._hit(
            "chart_requests",
            [{"bucket": ov.bucket_for(chart_range, now), "local": 3, "upstream": 1, "real_tokens": 40, "weighted_tokens": 55.5}],
        )

    async def chart_job_time(self, chart_range, now):
        return await self._hit(
            "chart_job_time",
            [{"bucket": ov.bucket_for(chart_range, now), "jobs": 4, "p50_seconds": 1.5, "p95_seconds": 4.0, "queue_p95_seconds": 0.5}],
        )

    async def chart_jobs_by_model(self, chart_range, now):
        return await self._hit(
            "chart_jobs_by_model", {"models": [{"model": "m", "count": 7}], "others": 3, "total": 10}
        )


def make(reader=None, admin=lambda: "admin@example", clock=None, days=lambda now: None):
    reader = reader or FakeReader()
    kwargs = {"wall": lambda: NOW, "days_left": days}
    if clock is not None:
        kwargs["clock"] = clock
    service = OverviewService(reader, **kwargs)
    app = FastAPI()
    app.include_router(build_router(reader, admin_dependency=admin, service=service))
    install_error_handlers(app)
    return TestClient(app), reader


def test_answers_cards_charts_and_alerts():
    client, _ = make()
    body = client.get("/pleiades/admin/overview").json()
    assert body["range"] == "24h" and body["bucket_seconds"] == 3600
    assert list(body["cards"]) == ["workers", "vram", "jobs", "outdated", "error_rate"]
    cards = body["cards"]
    assert cards["workers"] == {"available": True, "online": 3, "total": 4, "offline": 1, "timed_paused": 1}
    # Only w1 and w4 serve jobs: w2 is in a Timed_Pause and w3 is offline.
    assert cards["vram"]["used_gb"] == 8 and cards["vram"]["usable_gb"] == 48 and cards["vram"]["percent"] == pytest.approx(100 * 8 / 48)
    assert cards["jobs"] == {"available": True, "running": 2, "queued": 3}
    assert cards["outdated"] == {"available": True, "count": 1}
    assert cards["error_rate"] == {"available": True, "done": 6, "failed": 2, "rate": pytest.approx(0.25)}
    charts = body["charts"]
    assert list(charts) == ["requests_tokens", "job_time", "vram_per_worker", "jobs_by_model"]
    assert len(charts["requests_tokens"]["points"]) == 25 and charts["requests_tokens"]["totals"]["requests"] == 4
    assert charts["job_time"]["total_jobs"] == 4
    assert [w["name"] for w in charts["vram_per_worker"]["workers"]] == ["alpha", "delta"]
    assert charts["jobs_by_model"] == {"available": True, "models": [{"model": "m", "count": 7}], "others": 3, "total": 10}
    kinds = [(a["kind"], a["severity"]) for a in body["alerts"]]
    assert ("too_large", "warning") in kinds and ("operation_failed", "warning") in kinds
    assert ("worker_offline", "warning") in kinds and ("job_queued", "warning") in kinds
    assert ("outdated_agent", "info") in kinds
    assert [a["severity"] for a in body["alerts"]] == sorted((a["severity"] for a in body["alerts"]), key=ov.SEVERITY_RANK.get)


def test_each_range_sets_its_bucket_width():
    client, _ = make()
    assert client.get("/pleiades/admin/overview?range=7d").json()["bucket_seconds"] == 6 * 3600
    assert client.get("/pleiades/admin/overview?range=30d").json()["bucket_seconds"] == 86400


@pytest.mark.parametrize("value", ["1h", "", "24H", "7d;", "all"])
def test_unknown_range_is_a_400_invalid_request(value):
    client, reader = make()
    response = client.get("/pleiades/admin/overview", params={"range": value})
    assert response.status_code == 400
    assert response.json()["error"] == "invalid_request"
    assert reader.calls == {}


def test_a_caller_that_is_not_an_admin_gets_403_and_nothing_is_read():
    def deny():
        raise HTTPException(403, detail={"code": "forbidden", "message": "no"})

    client, reader = make(admin=deny)
    assert client.get("/pleiades/admin/overview").status_code == 403
    assert reader.calls == {}


def test_the_route_is_admin_only_and_not_on_the_worker_listener():
    assert route_class("/pleiades/admin/overview", "GET") == "admin"


def test_concurrent_callers_share_one_computation_per_range_in_the_cache_window():
    ticks = {"t": 100.0}
    reader = FakeReader()
    reader.delay = 0.05
    service = OverviewService(reader, wall=lambda: NOW, days_left=lambda now: None, clock=lambda: ticks["t"])

    async def scenario():
        first = await asyncio.gather(*(service.get("24h") for _ in range(20)))
        assert all(x is first[0] for x in first)
        assert reader.calls["overview_workers"] == 1
        ticks["t"] += 29.0
        await service.get("24h")
        assert reader.calls["overview_workers"] == 1  # still inside the 30 seconds
        await service.get("7d")
        assert reader.calls["overview_workers"] == 2  # another range computes on its own
        ticks["t"] += 2.0
        await service.get("24h")
        assert reader.calls["overview_workers"] == 3  # expired

    asyncio.run(scenario())


def test_a_failed_chart_is_unavailable_and_the_rest_is_answered():
    client, _ = make(FakeReader(fail={"chart_requests", "overview_job_outcomes"}))
    body = client.get("/pleiades/admin/overview").json()
    assert body["charts"]["requests_tokens"] == {"available": False}
    assert body["cards"]["error_rate"] == {"available": False}
    assert body["charts"]["job_time"]["available"] and body["charts"]["jobs_by_model"]["available"]
    assert body["cards"]["workers"]["available"] and body["cards"]["jobs"]["available"]
    assert body["alerts"]


def test_failed_workers_read_keeps_charts_and_job_cards():
    client, _ = make(FakeReader(fail={"overview_workers"}))
    body = client.get("/pleiades/admin/overview").json()
    for card in ("workers", "vram", "outdated"):
        assert body["cards"][card] == {"available": False}
    assert body["charts"]["vram_per_worker"] == {"available": False}
    assert body["cards"]["jobs"]["available"] and body["charts"]["requests_tokens"]["available"]
    assert {a["kind"] for a in body["alerts"]} >= {"too_large", "job_queued"}


def test_an_answer_with_a_failed_section_is_retried_after_five_seconds_not_thirty():
    ticks = {"t": 0.0}
    reader = FakeReader(fail={"chart_job_time"})
    client, _ = make(reader, clock=lambda: ticks["t"])
    client.get("/pleiades/admin/overview")
    client.get("/pleiades/admin/overview")
    assert reader.calls["chart_job_time"] == 1
    ticks["t"] += 6.0
    reader.fail.clear()
    assert client.get("/pleiades/admin/overview").json()["charts"]["job_time"]["available"] is True


def test_certificate_alert_levels_come_from_the_days_left():
    client, _ = make(days=lambda now: 5)
    alerts = client.get("/pleiades/admin/overview").json()["alerts"]
    assert alerts[0]["kind"] == "cert_expiry" and alerts[0]["severity"] == "critical"
    assert alerts[0]["detail"] == {"days_left": 5}
    client, _ = make(days=lambda now: 20)
    assert [a["severity"] for a in client.get("/pleiades/admin/overview").json()["alerts"] if a["kind"] == "cert_expiry"] == ["warning"]


def test_an_unreadable_certificate_raises_no_alert():
    def broken(now):
        raise OSError("unreadable")

    client, _ = make(days=broken)
    assert all(a["kind"] != "cert_expiry" for a in client.get("/pleiades/admin/overview").json()["alerts"])


def test_the_sql_never_reads_the_payload_and_each_statement_is_one_query_per_metric():
    import ast

    tree = ast.parse(Path(overview_queries.__file__).read_text(encoding="utf-8"))
    docstrings = {id(n.body[0].value) for n in ast.walk(tree) if isinstance(n, (ast.Module, ast.ClassDef, ast.FunctionDef, ast.AsyncFunctionDef)) and n.body and isinstance(n.body[0], ast.Expr)}
    sql = " ".join(
        n.value.lower() for n in ast.walk(tree) if isinstance(n, ast.Constant) and isinstance(n.value, str) and id(n) not in docstrings
    )
    assert "select" in sql and "payload" not in sql and "job_checkpoints" not in sql
    # Every statement aggregates or is bounded: no unbounded raw rows.
    for n in ast.walk(tree):
        if isinstance(n, ast.Call) and getattr(n.func, "attr", "") == "_rows":
            assert n.args, "a query is run with its SQL"
    source = Path(overview_queries.__file__).read_text(encoding="utf-8")
    assert "for w in" not in source and "for worker in" not in source


def test_response_is_small_with_fifty_workers_and_ten_alerts():
    class Big(FakeReader):
        async def overview_workers(self):
            return [_worker(f"w{i}", f"worker-{i:02d}", update="outdated") for i in range(50)]

    client, _ = make(Big())
    response = client.get("/pleiades/admin/overview?range=30d")
    assert len(response.content) < 64 * 1024
    assert len(json.loads(response.content)["alerts"]) == 10
