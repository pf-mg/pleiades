"""Migrations 0017 to 0019 against a real PostgreSQL (a throwaway database) (spec distributed-inference-workers,
Requirement 7.7 and the design Data Models).

They apply on top of 0016 and revert to it. The copy of 0019 marks the advertised models of ``shared`` workers as
``authorized``. ``fit_basis`` accepts only ``gpu``. The pause duration CHECK accepts 1800 to 28800 seconds.
"""
from __future__ import annotations

import pytest

pytest.importorskip("sqlalchemy")

from alembic import command  # noqa: E402
from sqlalchemy import create_engine, text  # noqa: E402
from sqlalchemy.exc import IntegrityError  # noqa: E402

from server.database import alembic_config, sqlalchemy_url, upgrade  # noqa: E402

NEW_TABLES = {"worker_safety_events", "worker_inventory", "worker_model_scope", "worker_schedules"}
NEW_WORKER_COLUMNS = {
    "safety_state", "safety_updated_at", "runtimes", "next_token_hash", "token_expires_at", "next_token_expires_at",
}  # fmt: skip
NEW_MODEL_COLUMNS = {"format", "quantization", "context_loaded", "fit_basis", "state"}


def _columns(conn, table: str) -> set:
    rows = conn.execute(
        text("SELECT column_name FROM information_schema.columns WHERE table_schema = 'pleiades' AND table_name = :t"),
        {"t": table},
    )
    return {r[0] for r in rows}


def _tables(conn) -> set:
    rows = conn.execute(text("SELECT table_name FROM information_schema.tables WHERE table_schema = 'pleiades'"))
    return {r[0] for r in rows}


def _version(conn) -> str:
    return conn.execute(text('SELECT version_num FROM "pleiades"."alembic_version"')).scalar_one()


def _refused(engine, sql: str) -> bool:
    try:
        with engine.begin() as conn:
            conn.execute(text(sql))
    except IntegrityError:
        return True
    return False


def _seed(conn) -> None:
    conn.execute(text("INSERT INTO pleiades.workers (id, name, sharing) VALUES ('s1', 'shared one', 'shared')"))
    conn.execute(text("INSERT INTO pleiades.workers (id, name, sharing) VALUES ('p1', 'private one', 'private')"))
    for worker, model in (("s1", "m-a"), ("s1", "m-b"), ("p1", "m-a")):
        conn.execute(
            text("INSERT INTO pleiades.worker_models (worker_id, model, runtime) VALUES (:w, :m, 'ollama')"),
            {"w": worker, "m": model},
        )
    # The same model on two runtimes must give one scope row.
    conn.execute(text("INSERT INTO pleiades.worker_models (worker_id, model, runtime) VALUES ('s1', 'm-a', 'llamacpp')"))


def test_0017_to_0019_apply_copy_scope_and_revert(database_url):
    upgrade(database_url, "0016")
    engine = create_engine(sqlalchemy_url(database_url))
    with engine.begin() as conn:
        _seed(conn)
        before_workers = conn.execute(text("SELECT id, name, sharing FROM pleiades.workers ORDER BY id")).all()
        before_models = conn.execute(text("SELECT worker_id, model, runtime FROM pleiades.worker_models ORDER BY 1, 2, 3")).all()
        assert not NEW_TABLES & _tables(conn)
    upgrade(database_url, "0019")
    with engine.connect() as conn:
        assert _version(conn) == "0019"
        assert NEW_TABLES <= _tables(conn)
        assert NEW_WORKER_COLUMNS <= _columns(conn, "workers")
        assert NEW_MODEL_COLUMNS <= _columns(conn, "worker_models")
        assert {"runtime", "args"} <= _columns(conn, "worker_allocations")
        scope = conn.execute(
            text('SELECT worker_id, model, "authorization" FROM pleiades.worker_model_scope ORDER BY 1, 2')
        ).all()
        assert [tuple(r) for r in scope] == [("s1", "m-a", "authorized"), ("s1", "m-b", "authorized")]
        row = conn.execute(text("SELECT safety_state, runtimes::text FROM pleiades.workers WHERE id = 's1'")).one()
        assert tuple(row) == ("ok", "[]")
        assert conn.execute(text("SELECT DISTINCT fit_basis, state FROM pleiades.worker_models")).all() == [("gpu", "serving")]
    command.downgrade(alembic_config(database_url), "0016")
    with engine.connect() as conn:
        assert _version(conn) == "0016"
        assert not NEW_TABLES & _tables(conn)
        assert not NEW_WORKER_COLUMNS & _columns(conn, "workers")
        assert not NEW_MODEL_COLUMNS & _columns(conn, "worker_models")
        assert conn.execute(text("SELECT id, name, sharing FROM pleiades.workers ORDER BY id")).all() == before_workers
        after = conn.execute(text("SELECT worker_id, model, runtime FROM pleiades.worker_models ORDER BY 1, 2, 3")).all()
        assert [r for r in after if r[2] == "ollama"] == [r for r in before_models if r[2] == "ollama"]
    upgrade(database_url)  # applies again
    engine.dispose()


def test_fit_basis_accepts_only_gpu_and_scope_checks_hold(database_url):
    upgrade(database_url)
    engine = create_engine(sqlalchemy_url(database_url))
    with engine.begin() as conn:
        conn.execute(text("INSERT INTO pleiades.workers (id, name) VALUES ('w1', 'one')"))
    insert = "INSERT INTO pleiades.worker_models (worker_id, model, runtime, fit_basis) VALUES ('w1', 'm', 'r', '{}')"
    for basis in ("cpu", "vulkan", ""):
        assert _refused(engine, insert.format(basis)), basis
    assert not _refused(engine, insert.format("gpu"))
    scope = "INSERT INTO pleiades.worker_model_scope (worker_id, model, \"authorization\", max_concurrency) VALUES ('w1', 'm', {}, {})"
    assert _refused(engine, scope.format("'maybe'", "1"))
    assert _refused(engine, scope.format("'authorized'", "0"))
    assert not _refused(engine, scope.format("'authorized'", "NULL"))
    engine.dispose()


def test_pause_duration_accepts_the_range_and_downgrade_clears_unlisted_pauses(database_url):
    upgrade(database_url)
    engine = create_engine(sqlalchemy_url(database_url))
    with engine.begin() as conn:
        conn.execute(text("INSERT INTO pleiades.workers (id, name) VALUES ('w1', 'one'), ('w2', 'two')"))

    def pause(worker: str, seconds: int) -> str:
        return (
            f"UPDATE pleiades.workers SET pause_started_at = now(), pause_duration_seconds = {seconds}, "
            f"paused_until = now() + interval '{seconds} seconds', paused_by = 'owner' WHERE id = '{worker}'"
        )

    for seconds in (1799, 0, 28801):
        assert _refused(engine, pause("w1", seconds)), seconds
    for seconds in (1800, 5400, 28800):
        assert not _refused(engine, pause("w1", seconds)), seconds
    assert not _refused(engine, pause("w1", 5400))  # unlisted before the downgrade
    assert not _refused(engine, pause("w2", 3600))  # listed
    command.downgrade(alembic_config(database_url), "0018")
    with engine.connect() as conn:
        rows = conn.execute(text("SELECT id, pause_duration_seconds, paused_by FROM pleiades.workers ORDER BY id")).all()
        assert [tuple(r) for r in rows] == [("w1", None, None), ("w2", 3600, "owner")]
    assert _refused(engine, pause("w1", 5400))  # the old list is back
    upgrade(database_url)
    engine.dispose()
