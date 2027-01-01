"""Migration 0014 against a real PostgreSQL (a throwaway database) (spec worker-model-push-and-panel, Requirements
1.1, 4.13, 11.11, 24.5).

It applies on top of 0013 and reverts to it without touching a row, and the database itself refuses a pause of
9 hours, a duration outside the fixed list and a row with only some of the four pause columns set.
"""
from __future__ import annotations

import pytest

pytest.importorskip("sqlalchemy")

from alembic import command  # noqa: E402
from sqlalchemy import create_engine, text  # noqa: E402
from sqlalchemy.exc import IntegrityError  # noqa: E402

from server.database import alembic_config, sqlalchemy_url, upgrade  # noqa: E402

NEW_TABLES = ("model_operations", "update_attempts")
NEW_WORKER_COLUMNS = {
    "agent_version", "capabilities", "update_state", "pause_started_at", "pause_duration_seconds", "paused_until",
    "paused_by",
}  # fmt: skip


def _version(conn) -> str:
    return conn.execute(text('SELECT version_num FROM "pleiades"."alembic_version"')).scalar_one()


def _tables(conn) -> set:
    rows = conn.execute(text("SELECT table_name FROM information_schema.tables WHERE table_schema = 'pleiades'"))
    return {r[0] for r in rows}


def _worker_columns(conn) -> set:
    rows = conn.execute(
        text("SELECT column_name FROM information_schema.columns WHERE table_schema = 'pleiades' AND table_name = 'workers'")
    )
    return {r[0] for r in rows}


def _set_pause(conn, **values) -> None:
    sets = ", ".join(f"{k} = {v}" for k, v in values.items())
    conn.execute(text(f"UPDATE pleiades.workers SET {sets} WHERE id = 'w1'"))


def _refused(engine, **values) -> bool:
    try:
        with engine.begin() as conn:
            _set_pause(conn, **values)
    except IntegrityError:
        return True
    return False


GOOD = {
    "pause_started_at": "now()",
    "pause_duration_seconds": "3600",
    "paused_until": "now() + interval '1 hour'",
    "paused_by": "'owner'",
}


def test_0014_applies_and_reverts_without_changing_a_row(database_url):
    upgrade(database_url, "0013")
    engine = create_engine(sqlalchemy_url(database_url))
    with engine.begin() as conn:
        conn.execute(text("INSERT INTO pleiades.workers (id, name) VALUES ('w1', 'one')"))
        before = conn.execute(text("SELECT id, name, state FROM pleiades.workers")).all()
        assert not NEW_WORKER_COLUMNS & _worker_columns(conn)
    upgrade(database_url, "0014")
    with engine.connect() as conn:
        assert _version(conn) == "0014"
        assert NEW_WORKER_COLUMNS <= _worker_columns(conn)
        assert set(NEW_TABLES) <= _tables(conn)
        row = conn.execute(
            text("SELECT capabilities::text, update_state, paused_until, paused_by FROM pleiades.workers")
        ).one()
        assert tuple(row) == ("[]", "current", None, None)  # no pause exists after the migration
        assert conn.execute(text("SELECT id, name, state FROM pleiades.workers")).all() == before
    command.downgrade(alembic_config(database_url), "0013")
    with engine.connect() as conn:
        assert _version(conn) == "0013"
        assert not NEW_WORKER_COLUMNS & _worker_columns(conn)
        assert not set(NEW_TABLES) & _tables(conn)
        assert conn.execute(text("SELECT id, name, state FROM pleiades.workers")).all() == before
    upgrade(database_url)  # applies again
    engine.dispose()


def test_the_database_refuses_a_bad_pause(database_url):
    upgrade(database_url)
    engine = create_engine(sqlalchemy_url(database_url))
    with engine.begin() as conn:
        conn.execute(text("INSERT INTO pleiades.workers (id, name) VALUES ('w1', 'one')"))

    # 9 hours: outside the list and past the 8-hour cap.
    assert _refused(
        engine, pause_started_at="now()", pause_duration_seconds="32400",
        paused_until="now() + interval '9 hours'", paused_by="'admin'",
    )  # fmt: skip
    # A deadline of 9 hours with a listed duration is refused by the cap.
    assert _refused(engine, **{**GOOD, "paused_until": "now() + interval '9 hours'"})
    # Durations outside 1800-28800 seconds (migration 0019 relaxed the fixed list), including 0 and a negative value.
    for seconds in ("60", "0", "-1800", "1799", "28801"):
        assert _refused(engine, **{**GOOD, "pause_duration_seconds": seconds}), seconds
    # A pauser that is neither owner nor admin.
    assert _refused(engine, **{**GOOD, "paused_by": "'worker'"})
    # Only some of the four pause columns set.
    for omitted in GOOD:
        partial = {k: v for k, v in GOOD.items() if k != omitted}
        assert _refused(engine, **partial), omitted
    with engine.connect() as conn:
        assert conn.execute(text("SELECT paused_until FROM pleiades.workers")).scalar_one() is None

    # Each listed duration, up to and including 8 hours, and a full clear are accepted.
    for seconds in (1800, 3600, 5400, 7200, 14400, 28800):
        assert not _refused(
            engine, **{**GOOD, "pause_duration_seconds": str(seconds), "paused_until": f"now() + interval '{seconds} seconds'"}
        ), seconds  # fmt: skip
    assert not _refused(engine, pause_started_at="NULL", pause_duration_seconds="NULL", paused_until="NULL", paused_by="NULL")
    engine.dispose()
