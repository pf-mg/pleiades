"""Panel reads from a real PostgreSQL (a throwaway database)."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone

import pytest

pytest.importorskip("sqlalchemy")
from sqlalchemy import create_engine, text  # noqa: E402

from server.admin.reader import PostgresPanelReader  # noqa: E402
from server.audit import AuditEvent, PostgresAuditLog  # noqa: E402
from server.database import sqlalchemy_url, upgrade  # noqa: E402


def test_reader_returns_workers_jobs_benchmarks_usage_and_auto_choices(database_url):
    upgrade(database_url)
    engine = create_engine(sqlalchemy_url(database_url))
    now = datetime.now(timezone.utc)
    with engine.begin() as conn:
        conn.execute(
            text(
                'INSERT INTO "pleiades"."workers" (id, name, state, token_hash, hardware, owner_user_id) '
                "VALUES ('w1', 'Box', 'online', 'secret-hash', CAST(:hw AS jsonb), '00000000-0000-4000-8000-00000000000a'), "
                "('w2', 'Gone', 'revoked', NULL, '{}'::jsonb, NULL)"
            ),
            {"hw": '{"gpus": [{"name": "RTX", "vram_total_gb": 24, "vram_free_gb": 20}]}'},
        )
        conn.execute(
            text('INSERT INTO "pleiades"."identities" (user_id, email) VALUES (CAST(:u AS uuid), \'ana@example\')'),
            {"u": "00000000-0000-4000-8000-00000000000a"},
        )
        conn.execute(
            text(
                'INSERT INTO "pleiades"."worker_models" (worker_id, model, runtime, loaded, max_concurrency) '
                "VALUES ('w1', 'm1', 'ollama', true, 3), ('w1', 'm2', 'ollama', false, 5)"
            )
        )
        conn.execute(
            text(
                'INSERT INTO "pleiades"."jobs" (id, user_id, model, state, worker_id, payload) VALUES '
                "('j1', '00000000-0000-4000-8000-00000000000a', 'm1', 'running', 'w1', '{\"messages\": []}'), "
                "('j2', '00000000-0000-4000-8000-00000000000b', 'm1', 'queued', NULL, NULL)"
            )
        )
        conn.execute(
            text(
                'INSERT INTO "pleiades"."model_benchmarks" (worker_id, model, runtime, concurrency, tokens_per_second, at) '
                "VALUES ('w1', 'm1', 'ollama', 1, 10, now() - interval '2 hours'), "
                "('w1', 'm1', 'ollama', 1, 12, now()), ('w1', 'm1', 'ollama', 4, 30, now())"
            )
        )
        conn.execute(
            text(
                'INSERT INTO "pleiades"."usage" (user_id, email, model, requested_model, worker_id, input_tokens, output_tokens, '
                "weight, weighted_tokens, local) VALUES "
                "('00000000-0000-4000-8000-00000000000a', 'Ana@example', 'm1', 'm1', 'w1', 5, 7, 0, 0, true), "
                "('00000000-0000-4000-8000-00000000000b', 'bob@example', 'm1', 'm1', 'w1', 1, 1, 1, 2, false)"
            )
        )
        conn.execute(text('INSERT INTO "pleiades"."quota_overrides" (user_id, limit_5h, updated_by) VALUES (\'00000000-0000-4000-8000-00000000000c\', 10, \'a\')'))
        conn.execute(
            text(
                'INSERT INTO "pleiades"."auto_decisions" (user_id, tier, model, downgraded) VALUES '
                "('00000000-0000-4000-8000-00000000000a', 1, 'm1', false), ('00000000-0000-4000-8000-00000000000a', 1, 'm1', false), ('00000000-0000-4000-8000-00000000000a', 3, 'm1', true)"
            )
        )
    reader = PostgresPanelReader(database_url)
    since = now - timedelta(days=1)
    try:
        workers = asyncio.run(reader.workers(since))
        assert [w["id"] for w in workers] == ["w1"]
        worker = workers[0]
        assert "token_hash" not in worker
        assert worker["active_jobs"] == 1 and worker["capacity"] == 3
        assert worker["local_usage"] == {"requests": 1, "input_tokens": 5, "output_tokens": 7}
        # The owner is the User_Id; the e-mail is the label of the identity store.
        assert (worker["owner_user_id"], worker["owner_email"]) == ("00000000-0000-4000-8000-00000000000a", "ana@example")
        assert asyncio.run(reader.owner_labels(["00000000-0000-4000-8000-00000000000a", "00000000-0000-4000-8000-00000000000b"])) == {"00000000-0000-4000-8000-00000000000a": "ana@example"}
        jobs = asyncio.run(reader.jobs("queued", 10))
        assert [j["id"] for j in jobs] == ["j2"] and "payload" not in jobs[0]
        rows = asyncio.run(reader.benchmarks("m1", None))
        assert {(r["concurrency"], r["tokens_per_second"]) for r in rows} == {(1, 12.0), (4, 30.0)}
        assert rows[0]["worker_name"] == "Box"
        assert asyncio.run(reader.quota_users(since)) == [
            {"user_id": "00000000-0000-4000-8000-00000000000a", "email": "ana@example"},
            {"user_id": "00000000-0000-4000-8000-00000000000b", "email": "bob@example"},
            {"user_id": "00000000-0000-4000-8000-00000000000c", "email": None},
        ]
        local = asyncio.run(reader.local_usage(since))
        assert [(r["worker_name"], r["user_id"], r["email"], r["requests"]) for r in local] == [
            ("Box", "00000000-0000-4000-8000-00000000000a", "ana@example", 1)
        ]
        choices = asyncio.run(reader.auto_choices(since))
        assert choices == [
            {"tier": 1, "model": "m1", "downgraded": False, "count": 2},
            {"tier": 3, "model": "m1", "downgraded": True, "count": 1},
        ]
    finally:
        reader.dispose()
        engine.dispose()


def test_audit_query_filters_by_person_action_and_period(database_url):
    upgrade(database_url)
    log = PostgresAuditLog(database_url)

    async def scenario():
        await log.record(AuditEvent("ana@example", "quota.override_set", "bob", "192.0.2.1"))
        await log.record(AuditEvent("ana@example", "model.state_changed", "m1", "192.0.2.1"))
        await log.record(AuditEvent("carl@example", "model.state_changed", "m2", "192.0.2.2"))
        now = datetime.now(timezone.utc)
        by_actor = await log.query(actor="ana@example")
        by_action = await log.query(action="model.state_changed")
        both = await log.query(actor="carl@example", action="model.state_changed")
        future = await log.query(since=now + timedelta(hours=1))
        past = await log.query(until=now - timedelta(hours=1))
        return by_actor, by_action, both, future, past

    by_actor, by_action, both, future, past = asyncio.run(scenario())
    assert [r.action for r in by_actor] == ["model.state_changed", "quota.override_set"]
    assert [r.target for r in by_action] == ["m2", "m1"]
    assert [r.target for r in both] == ["m2"]
    assert future == [] and past == []
