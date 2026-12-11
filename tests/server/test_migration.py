"""Schema migration tests (worker-runtimes task 10.2).

Feature: worker-runtimes, Property 8: Migração de esquema é idempotente e preserva dados
Feature: worker-runtimes, Property 9: Runtime ausente assume `ollama`

**Validates: Requirements 4.1, 4.2, 4.3, 4.4, 4.6, 4.7**

Every test uses its own temporary SQLite file (tmp_path); the real
data/pleiades.db is never touched.
"""
import sqlite3

import pytest
from sqlalchemy import create_engine

from server.legacy import database
from server.legacy import models_orm  # noqa: F401  (registers tables on Base)
from server.legacy.database import Base, migrate

OLD_NODES = """
CREATE TABLE nodes (
    node_id VARCHAR NOT NULL,
    node_name VARCHAR NOT NULL,
    status VARCHAR NOT NULL,
    local_api_url VARCHAR NOT NULL,
    local_api_shared_secret VARCHAR NOT NULL,
    last_heartbeat_at DATETIME,
    ollama_safe_to_use BOOLEAN NOT NULL,
    ollama_security_json TEXT NOT NULL,
    created_at DATETIME NOT NULL,
    PRIMARY KEY (node_id)
)
"""

OLD_NODE_MODELS = """
CREATE TABLE node_models (
    id INTEGER NOT NULL,
    node_id VARCHAR NOT NULL,
    model_name VARCHAR NOT NULL,
    locally_available BOOLEAN NOT NULL,
    locally_shared BOOLEAN NOT NULL,
    centrally_allowed BOOLEAN NOT NULL,
    available_for_inference BOOLEAN NOT NULL,
    last_seen_at DATETIME NOT NULL,
    PRIMARY KEY (id),
    UNIQUE (node_id, model_name)
)
"""

NODE_ROWS = [
    ("n1", "worker-one", "active", "http://127.0.0.1:9000", "s1", "2024-01-01 00:00:00", 1, '{"a": 1}', "2024-01-01 00:00:00"),
    ("n2", "worker-two", "inactive", "", "", None, 0, "{}", "2024-02-01 00:00:00"),
]
MODEL_ROWS = [
    (1, "n1", "llama3", 1, 1, 1, 1, "2024-01-02 00:00:00"),
    (2, "n1", "qwen", 1, 0, 0, 0, "2024-01-03 00:00:00"),
    (3, "n2", "llama3", 0, 0, 1, 0, "2024-02-02 00:00:00"),
]


def _make_old_db(path):
    """Create a database in the pre-runtime schema with sample rows."""
    conn = sqlite3.connect(path)
    try:
        conn.execute(OLD_NODES)
        conn.execute(OLD_NODE_MODELS)
        conn.execute("CREATE INDEX ix_node_models_node_id ON node_models (node_id)")
        conn.execute("CREATE INDEX ix_node_models_model_name ON node_models (model_name)")
        conn.executemany("INSERT INTO nodes VALUES (?,?,?,?,?,?,?,?,?)", NODE_ROWS)
        conn.executemany("INSERT INTO node_models VALUES (?,?,?,?,?,?,?,?)", MODEL_ROWS)
        conn.commit()
    finally:
        conn.close()
    # applications and jobs are unchanged by this spec: use the real tables.
    eng = create_engine(f"sqlite:///{path}")
    try:
        Base.metadata.create_all(
            bind=eng,
            tables=[Base.metadata.tables["applications"], Base.metadata.tables["jobs"]],
        )
    finally:
        eng.dispose()
    conn = sqlite3.connect(path)
    try:
        conn.execute(
            "INSERT INTO applications (application_id, name, description, owner_id, system_id, status,"
            " created_at, updated_at, created_by, is_active, requests_per_minute, max_concurrent_jobs,"
            " max_payload_size_mb, linked_node_id, application_type)"
            " VALUES ('a1','app','','local','demo','active','2024-01-01','2024-01-01','system',1,60,3,10,'n1','node_console')"
        )
        conn.execute(
            "INSERT INTO jobs (job_id, application_id, api_key_id, application_type, owner_id, system_id,"
            " model, status, created_at, node_id, duration_ms, input_size_chars, output_size_chars,"
            " ollama_security_status, prompt, response, file_text, raw_payload, raw_request, raw_response)"
            " VALUES ('j1','a1','k1','external','local','demo','llama3','done','2024-01-05','n1',5,1,2,"
            " '{}','r','r','r','r','r','r')"
        )
        conn.commit()
    finally:
        conn.close()


def _run_migrate(path):
    eng = create_engine(f"sqlite:///{path}")
    try:
        migrate(eng)
    finally:
        eng.dispose()


def _snapshot(path):
    """Schema (sqlite_master) and all rows of the relevant tables."""
    conn = sqlite3.connect(path)
    try:
        schema = conn.execute(
            "SELECT type, name, tbl_name, sql FROM sqlite_master ORDER BY type, name"
        ).fetchall()
        rows = {
            t: conn.execute(f"SELECT * FROM {t} ORDER BY 1").fetchall()
            for t in ("nodes", "node_models", "applications", "jobs")
            if conn.execute("SELECT 1 FROM sqlite_master WHERE name=?", (t,)).fetchone()
        }
        return schema, rows
    finally:
        conn.close()


def _cols(path, table):
    conn = sqlite3.connect(path)
    try:
        return [r[1] for r in conn.execute(f"PRAGMA table_info({table})").fetchall()]
    finally:
        conn.close()


def test_migrates_old_schema_preserving_data(tmp_path):
    db = tmp_path / "old.db"
    _make_old_db(db)
    before = _snapshot(db)[1]

    _run_migrate(db)

    _, after = _snapshot(db)
    # node_models: same rows, 'runtime' inserted as 4th column with value 'ollama'
    assert len(after["node_models"]) == len(before["node_models"])
    for old, new in zip(before["node_models"], after["node_models"]):
        assert new[:3] == old[:3]
        assert new[3] == "ollama"
        assert new[4:] == old[3:]
    # nodes: old values intact, new vllm columns take defaults
    assert "vllm_safe_to_use" in _cols(db, "nodes")
    assert "vllm_security_json" in _cols(db, "nodes")
    for old, new in zip(before["nodes"], after["nodes"]):
        assert new[: len(old)] == old
        assert new[len(old):] == (0, "{}")
    assert after["applications"] == before["applications"]
    assert after["jobs"] == before["jobs"]


def test_new_unique_constraint_allows_same_model_in_vllm(tmp_path):
    db = tmp_path / "old.db"
    _make_old_db(db)
    _run_migrate(db)

    conn = sqlite3.connect(db)
    try:
        ins = (
            "INSERT INTO node_models (node_id, model_name, runtime, locally_available, locally_shared,"
            " centrally_allowed, available_for_inference, last_seen_at)"
            " VALUES ('n1','llama3',?,1,1,1,1,'2024-03-01')"
        )
        conn.execute(ins, ("vllm",))  # same (node, model), other runtime: allowed
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(ins, ("ollama",))  # duplicate of migrated row
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(ins, ("vllm",))
        conn.rollback()
    finally:
        conn.close()


def test_migration_is_idempotent(tmp_path):
    db = tmp_path / "old.db"
    _make_old_db(db)
    _run_migrate(db)
    first = _snapshot(db)
    _run_migrate(db)
    assert _snapshot(db) == first


def test_migrated_schema_matches_orm_columns(tmp_path):
    db = tmp_path / "old.db"
    _make_old_db(db)
    _run_migrate(db)
    for table in ("nodes", "node_models"):
        orm_cols = {c.name for c in Base.metadata.tables[table].columns}
        assert orm_cols == set(_cols(db, table))


def test_new_database_gets_final_schema_without_migration_changes(tmp_path):
    db = tmp_path / "new.db"
    _run_migrate(db)  # empty file: nothing to migrate, must not create or fail
    assert _snapshot(db)[1] == {}

    eng = create_engine(f"sqlite:///{db}")
    try:
        migrate(eng)
        Base.metadata.create_all(bind=eng)
    finally:
        eng.dispose()
    first = _snapshot(db)
    assert "runtime" in _cols(db, "node_models")
    assert "vllm_safe_to_use" in _cols(db, "nodes")

    _run_migrate(db)  # migrating the fresh final schema is a no-op
    assert _snapshot(db) == first

    conn = sqlite3.connect(db)
    try:
        ins = (
            "INSERT INTO node_models (node_id, model_name, runtime, locally_available, locally_shared,"
            " centrally_allowed, available_for_inference, last_seen_at)"
            " VALUES ('n1','m',?,1,1,1,1,'2024-03-01')"
        )
        conn.execute(ins, ("ollama",))
        conn.execute(ins, ("vllm",))
        with pytest.raises(sqlite3.IntegrityError):
            conn.execute(ins, ("vllm",))
        conn.rollback()
    finally:
        conn.close()


def test_failure_midway_rolls_back_and_leaves_old_db_intact(tmp_path, monkeypatch):
    db = tmp_path / "old.db"
    _make_old_db(db)
    before = _snapshot(db)

    real_rebuild = database._rebuild_node_models

    def failing_rebuild(conn):
        real_rebuild(conn)  # table already swapped inside the transaction
        raise RuntimeError("simulated failure after rebuild")

    monkeypatch.setattr(database, "_rebuild_node_models", failing_rebuild)

    eng = create_engine(f"sqlite:///{db}")
    try:
        with pytest.raises(RuntimeError, match="simulated failure"):
            migrate(eng)
    finally:
        eng.dispose()

    # identical schema (no runtime column, no vllm columns, old constraint) and rows
    assert _snapshot(db) == before
    assert "runtime" not in _cols(db, "node_models")
    assert "vllm_safe_to_use" not in _cols(db, "nodes")

    # and a later migration without the fault still succeeds
    monkeypatch.undo()
    _run_migrate(db)
    assert "runtime" in _cols(db, "node_models")
