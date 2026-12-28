"""Overview_Data from a real PostgreSQL (a throwaway database): SQL aggregation, partial failure, the cost budget.

Spec worker-model-push-and-panel, Requirements 14.3-14.6, 15.3, 15.5 and 15.6.
"""
from __future__ import annotations

import asyncio
import json
import time
from datetime import datetime, timedelta, timezone

import pytest

pytest.importorskip("sqlalchemy")
from sqlalchemy import create_engine, text  # noqa: E402

from server.admin import overview as ov  # noqa: E402
from server.admin.overview_routes import OverviewService  # noqa: E402
from server.admin.reader import PostgresPanelReader  # noqa: E402
from server.database import sqlalchemy_url, upgrade  # noqa: E402

USER = "00000000-0000-4000-8000-00000000000a"


def _service(reader, **kwargs):
    return OverviewService(reader, days_left=lambda now: None, **kwargs)


def _seed_small(engine, now):
    with engine.begin() as conn:
        conn.execute(
            text(
                'INSERT INTO "pleiades"."workers" (id, name, state, hardware, update_state, last_heartbeat_at, '
                "pause_started_at, pause_duration_seconds, paused_until, paused_by) VALUES "
                "('w1', 'Alpha', 'online', CAST(:hw AS jsonb), 'current', :now, NULL, NULL, NULL, NULL), "
                "('w2', 'Beta', 'online', CAST(:hw AS jsonb), 'outdated', :now, :now, 3600, :later, 'admin'), "
                "('w3', 'Gamma', 'offline', '{}'::jsonb, 'current', :old, NULL, NULL, NULL, NULL), "
                "('w4', 'Gone', 'revoked', '{}'::jsonb, 'outdated', :old, NULL, NULL, NULL, NULL)"
            ),
            {
                "hw": '{"gpus": [{"name": "g", "vram_total_gb": 24, "vram_free_gb": 20}]}',
                "now": now,
                "later": now + timedelta(hours=1),
                "old": now - timedelta(hours=2),
            },
        )
        conn.execute(
            text(
                'INSERT INTO "pleiades"."worker_models" (worker_id, model, runtime, loaded, max_concurrency, fit_status) VALUES '
                "('w1', 'big', 'ollama', true, 1, 'too_large'), ('w1', 'ok', 'ollama', true, 1, 'fits'), "
                "('w2', 'big', 'ollama', true, 1, 'offloaded'), ('w4', 'big', 'ollama', true, 1, 'too_large')"
            )
        )
        # w1/big is allocated, w2/big is only announced, w4 is revoked.
        conn.execute(
            text(
                'INSERT INTO "pleiades"."worker_allocations" (worker_id, model, requested_by, state) VALUES '
                "('w1', 'big', 'admin', 'active'), ('w4', 'big', 'admin', 'active')"
            )
        )
        conn.execute(
            text(
                'INSERT INTO "pleiades"."model_operations" (worker_id, kind, model, requested_by, state, result_code, started_at, finished_at) VALUES '
                "('w1', 'push', 'm', 'admin', 'failed', 'stalled', :t1, :t1), "
                "('w1', 'push', 'm', 'admin', 'completed', NULL, :t1, :t1), "
                "('w1', 'push', 'm', 'admin', 'failed', 'stalled', :old, :old)"
            ),
            {"t1": now - timedelta(hours=1), "old": now - timedelta(hours=30)},
        )
        conn.execute(
            text(
                'INSERT INTO "pleiades"."update_attempts" (worker_id, target_version, state, result_code, started_at, finished_at) VALUES '
                "('w2', '2.0.0', 'rolled_back', 'no_reconnect', :t1, :t1), ('w2', '2.0.0', 'current', NULL, :t1, :t1)"
            ),
            {"t1": now - timedelta(minutes=30)},
        )
        jobs = [("j%d" % i, "m1", "done", 2 + i, 1) for i in range(1, 5)]  # run 2-5 s, waited 1 s
        for job_id, model, state, run, wait in jobs:
            conn.execute(
                text(
                    'INSERT INTO "pleiades"."jobs" (id, user_id, model, state, worker_id, payload, created_at, started_at, finished_at) '
                    "VALUES (:id, :u, :m, :s, 'w1', CAST('{\"messages\": [\"secret\"]}' AS jsonb), :c, :st, :f)"
                ),
                {
                    "id": job_id,
                    "u": USER,
                    "m": model,
                    "s": state,
                    "c": now - timedelta(minutes=10) - timedelta(seconds=wait),
                    "st": now - timedelta(minutes=10),
                    "f": now - timedelta(minutes=10) + timedelta(seconds=run),
                },
            )
        extra = [
            ("j10", "m2", "failed", now - timedelta(hours=2)),
            ("j11", "m2", "max_retries_exceeded", now - timedelta(hours=3)),
            ("j12", "m2", "done", now - timedelta(hours=30)),  # outside the error window
            ("j13", "m2", "running", None),
            ("j14", "m3", "queued", None),
            ("j15", "m3", "queued", None),
        ]
        for job_id, model, state, finished in extra:
            created = now - timedelta(minutes=12) if state == "queued" else now - timedelta(hours=1 if finished is None else 31)
            conn.execute(
                text(
                    'INSERT INTO "pleiades"."jobs" (id, user_id, model, state, created_at, finished_at, started_at) '
                    "VALUES (:id, :u, :m, :s, :c, :f, :f)"
                ),
                {"id": job_id, "u": USER, "m": model, "s": state, "c": created, "f": finished},
            )
        # Usage: two buckets, local and upstream rows.
        for model, local, at, i, o, w in (
            ("m1", True, now - timedelta(minutes=5), 10, 20, 2.5),
            ("m1", True, now - timedelta(minutes=6), 1, 1, 0.5),
            ("up", False, now - timedelta(minutes=7), 5, 5, 5),
            ("m1", True, now - timedelta(hours=5), 7, 3, 1),
            ("m1", True, now - timedelta(days=10), 100, 100, 100),  # outside 24h, inside 30d
        ):
            conn.execute(
                text(
                    'INSERT INTO "pleiades"."usage" (user_id, email, model, requested_model, worker_id, input_tokens, output_tokens, '
                    "weight, weighted_tokens, local, at) VALUES (:u, 'x@example', :m, :m, 'w1', :i, :o, 1, :w, :l, :at)"
                ),
                {"u": USER, "m": model, "i": i, "o": o, "w": w, "l": local, "at": at},
            )


def test_aggregations_on_a_known_dataset(database_url):
    upgrade(database_url)
    engine = create_engine(sqlalchemy_url(database_url))
    now = datetime.now(timezone.utc).replace(microsecond=0)
    _seed_small(engine, now)
    reader = PostgresPanelReader(database_url)
    service = _service(reader, wall=lambda: now)
    body = asyncio.run(service.get("24h"))
    cards = body["cards"]
    assert cards["workers"] == {"available": True, "online": 2, "total": 3, "offline": 1, "timed_paused": 1}
    assert cards["vram"]["used_gb"] == 4 and cards["vram"]["usable_gb"] == 24  # only w1: w2 is paused, w3 offline
    assert cards["jobs"] == {"available": True, "running": 1, "queued": 2}
    assert cards["outdated"]["count"] == 1  # the revoked worker is not counted
    # Finished in the last 24 hours: 4 done, 1 failed, 1 max_retries_exceeded; j12 ended 30 hours ago.
    assert cards["error_rate"]["done"] == 4 and cards["error_rate"]["failed"] == 2
    assert cards["error_rate"]["rate"] == pytest.approx(2 / 6)

    requests = body["charts"]["requests_tokens"]
    assert requests["totals"]["requests"] == 4 and requests["totals"]["local"] == 3 and requests["totals"]["upstream"] == 1
    assert requests["totals"]["real_tokens"] == 30 + 2 + 10 + 10
    assert requests["totals"]["weighted_tokens"] == pytest.approx(2.5 + 0.5 + 5 + 1)
    stamps = [datetime.fromisoformat(p["t"]) for p in requests["points"]]
    assert stamps == ov.bucket_starts("24h", now) and len(stamps) == 25

    job_time = body["charts"]["job_time"]
    assert job_time["total_jobs"] == 4
    filled = [p for p in job_time["points"] if p["jobs"]]
    assert sum(p["jobs"] for p in filled) == 4
    # The four jobs ran 3, 4, 5 and 6 seconds: p50 is 4.5 and p95 is 5.85 (linear interpolation).
    assert [(p["p50_seconds"], p["p95_seconds"]) for p in filled] == [(pytest.approx(4.5), pytest.approx(5.85))]
    assert all(p["queue_p95_seconds"] == pytest.approx(1.0) for p in filled)
    assert all(p["p50_seconds"] is None for p in job_time["points"] if not p["jobs"])

    assert body["charts"]["vram_per_worker"]["workers"] == [
        {"worker_id": "w1", "name": "Alpha", "used_gb": 4.0, "usable_gb": 24.0}
    ]
    by_model = body["charts"]["jobs_by_model"]
    # Created inside 24 hours: j1-j4 (m1), j13 (m2, running), j14 and j15 (m3, queued). The others are 31 hours old.
    assert by_model["total"] == 7 and by_model["models"][0] == {"model": "m1", "count": 4}  # j12 created 31 h ago is out
    assert by_model["others"] == 0 or by_model["total"] == sum(m["count"] for m in by_model["models"]) + by_model["others"]

    alerts = {(a["kind"], a["worker_id"], a["model"]) for a in body["alerts"]}
    assert ("too_large", "w1", "big") in alerts
    assert ("too_large", "w2", "big") not in alerts  # announced, not allocated
    assert ("too_large", "w4", "big") not in alerts  # revoked
    assert ("operation_failed", "w1", "m") in alerts and ("operation_failed", "w2", None) in alerts
    assert sum(1 for a in body["alerts"] if a["kind"] == "operation_failed") == 2  # the 30-hour-old one is out
    assert ("job_queued", None, "m3") in alerts
    assert ("outdated_agent", "w2", None) in alerts
    assert ("worker_offline", "w3", None) in alerts
    json.dumps(body)  # JSON-ready, and no payload text anywhere
    assert "secret" not in json.dumps(body)
    reader.dispose()
    engine.dispose()


def test_jobs_by_model_keeps_eight_models_and_counts_the_rest_as_others(database_url):
    upgrade(database_url)
    engine = create_engine(sqlalchemy_url(database_url))
    now = datetime.now(timezone.utc)
    with engine.begin() as conn:
        for index in range(11):
            for n in range(11 - index):  # model 0 has 11 jobs ... model 10 has 1
                conn.execute(
                    text('INSERT INTO "pleiades"."jobs" (id, user_id, model, state, created_at) VALUES (:id, :u, :m, \'done\', :c)'),
                    {"id": f"j{index}-{n}", "u": USER, "m": f"m{index:02d}", "c": now - timedelta(minutes=5)},
                )
    reader = PostgresPanelReader(database_url)
    result = asyncio.run(reader.chart_jobs_by_model("24h", now))
    assert [m["model"] for m in result["models"]] == [f"m{i:02d}" for i in range(8)]
    assert result["total"] == 66 and result["others"] == 3 + 2 + 1
    reader.dispose()
    engine.dispose()


def test_a_failing_statement_marks_only_its_section_unavailable(database_url):
    upgrade(database_url)
    engine = create_engine(sqlalchemy_url(database_url))
    with engine.begin() as conn:
        conn.execute(text('ALTER TABLE "pleiades"."jobs" RENAME TO "jobs_moved"'))
    reader = PostgresPanelReader(database_url)
    body = asyncio.run(_service(reader).get("24h"))
    assert body["cards"]["jobs"] == {"available": False} and body["cards"]["error_rate"] == {"available": False}
    assert body["charts"]["job_time"] == {"available": False} and body["charts"]["jobs_by_model"] == {"available": False}
    assert body["cards"]["workers"]["available"] and body["charts"]["requests_tokens"]["available"]
    assert body["charts"]["vram_per_worker"]["available"]
    reader.dispose()
    engine.dispose()


def test_budget_fifty_workers_one_million_usage_rows(database_url):
    """Requirement 15.5: under 500 ms and under 64 KB, for each range."""
    upgrade(database_url)
    engine = create_engine(sqlalchemy_url(database_url))
    now = datetime.now(timezone.utc)
    with engine.begin() as conn:
        conn.execute(
            text(
                'INSERT INTO "pleiades"."workers" (id, name, state, hardware, update_state) '
                "SELECT 'w' || g, 'worker-' || g, CASE WHEN g % 5 = 0 THEN 'offline' ELSE 'online' END, "
                'CAST(\'{"gpus": [{"name": "g", "vram_total_gb": 24, "vram_free_gb": 10}]}\' AS jsonb), '
                "CASE WHEN g % 3 = 0 THEN 'outdated' ELSE 'current' END FROM generate_series(1, 50) g"
            )
        )
        conn.execute(
            text(
                'INSERT INTO "pleiades"."usage" (user_id, email, model, requested_model, worker_id, input_tokens, output_tokens, '
                "weight, weighted_tokens, local, at) "
                "SELECT CAST(:u AS uuid), 'x@example', 'model-' || (g % 20), 'model-' || (g % 20), 'w' || (1 + g % 50), "
                "g % 500, g % 300, 1, g % 700, g % 2 = 0, CAST(:now AS timestamptz) - (g * interval '2592 milliseconds') "
                "FROM generate_series(1, 1000000) g"
            ),
            {"u": USER, "now": now},
        )
        conn.execute(
            text(
                'INSERT INTO "pleiades"."jobs" (id, user_id, model, state, worker_id, created_at, started_at, finished_at) '
                "SELECT 'j' || g, CAST(:u AS uuid), 'model-' || (g % 30), CASE WHEN g % 10 = 0 THEN 'failed' ELSE 'done' END, "
                "'w' || (1 + g % 50), CAST(:now AS timestamptz) - (g * interval '40 seconds'), "
                "CAST(:now AS timestamptz) - (g * interval '40 seconds') + interval '2 seconds', "
                "CAST(:now AS timestamptz) - (g * interval '40 seconds') + interval '9 seconds' FROM generate_series(1, 60000) g"
            ),
            {"u": USER, "now": now},
        )
    with engine.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
        conn.execute(text("ANALYZE"))
    reader = PostgresPanelReader(database_url)
    for chart_range in ov.CHART_RANGES:
        service = _service(reader, wall=lambda: now)
        started = time.perf_counter()
        body = asyncio.run(service.compute(chart_range))
        elapsed = time.perf_counter() - started
        assert elapsed < 0.5, f"{chart_range} took {elapsed:.3f}s"
        assert len(json.dumps(body).encode()) < 64 * 1024
        assert body["charts"]["requests_tokens"]["totals"]["requests"] > 0
    reader.dispose()
    engine.dispose()
