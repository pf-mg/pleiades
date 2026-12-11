import logging
from pathlib import Path
from sqlalchemy import create_engine, text
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.orm import DeclarativeBase, sessionmaker
from server.legacy.config import get_settings

logger = logging.getLogger(__name__)


class Base(DeclarativeBase):
    pass


def _db_url() -> str:
    path = Path(get_settings().db_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    return f"sqlite:///{path}"


engine = create_engine(_db_url(), connect_args={"check_same_thread": False})
SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, expire_on_commit=False)


def get_db():
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


# ---------------------------------------------------------------------------
# Schema migration (SQLite, idempotent)
#
# Physical names (nodes, node_models, node_id, ollama_*) are kept; the ORM uses
# logical worker names. The migration only adds columns and, when needed,
# rebuilds node_models so the unique constraint becomes
# (node_id, model_name, runtime). SQLite cannot alter a constraint in place,
# so the rebuild copies rows into a new table, checks the row count, then swaps
# tables. Everything runs in one transaction: any failure rolls back and leaves
# the previous schema and data untouched.
# ---------------------------------------------------------------------------

_NODE_MODELS_DDL = """
CREATE TABLE node_models_new (
    id INTEGER NOT NULL,
    node_id VARCHAR NOT NULL,
    model_name VARCHAR NOT NULL,
    runtime VARCHAR NOT NULL DEFAULT 'ollama',
    locally_available BOOLEAN NOT NULL,
    locally_shared BOOLEAN NOT NULL,
    centrally_allowed BOOLEAN NOT NULL,
    available_for_inference BOOLEAN NOT NULL,
    last_seen_at DATETIME NOT NULL,
    PRIMARY KEY (id),
    UNIQUE (node_id, model_name, runtime)
)
"""

_NODE_MODELS_COLUMNS = (
    "id, node_id, model_name, runtime, locally_available, locally_shared, "
    "centrally_allowed, available_for_inference, last_seen_at"
)


def _has_table(conn: Connection, table: str) -> bool:
    row = conn.exec_driver_sql(
        "SELECT 1 FROM sqlite_master WHERE type='table' AND name=?", (table,)
    ).fetchone()
    return row is not None


def _columns(conn: Connection, table: str) -> set[str]:
    return {r[1] for r in conn.exec_driver_sql(f"PRAGMA table_info({table})").fetchall()}


def _has_legacy_unique(conn: Connection, table: str) -> bool:
    """True if a unique index/constraint on exactly (node_id, model_name) exists."""
    for idx in conn.exec_driver_sql(f"PRAGMA index_list({table})").fetchall():
        name, unique = idx[1], idx[2]
        if not unique:
            continue
        cols = [r[2] for r in conn.exec_driver_sql(f"PRAGMA index_info({name})").fetchall()]
        if cols == ["node_id", "model_name"]:
            return True
    return False


def _rebuild_node_models(conn: Connection) -> None:
    before = conn.exec_driver_sql("SELECT COUNT(*) FROM node_models").scalar()
    conn.exec_driver_sql("DROP TABLE IF EXISTS node_models_new")
    conn.exec_driver_sql(_NODE_MODELS_DDL)
    conn.exec_driver_sql(
        f"INSERT INTO node_models_new ({_NODE_MODELS_COLUMNS}) "
        f"SELECT {_NODE_MODELS_COLUMNS} FROM node_models"
    )
    copied = conn.exec_driver_sql("SELECT COUNT(*) FROM node_models_new").scalar()
    if copied != before:
        raise RuntimeError("row count mismatch while rebuilding node_models")
    conn.exec_driver_sql("DROP TABLE node_models")
    conn.exec_driver_sql("ALTER TABLE node_models_new RENAME TO node_models")
    conn.exec_driver_sql("CREATE INDEX ix_node_models_node_id ON node_models (node_id)")
    conn.exec_driver_sql("CREATE INDEX ix_node_models_model_name ON node_models (model_name)")


def migrate(target: Engine | None = None) -> None:
    """Bring an existing SQLite database to the final schema. Idempotent.

    A database without the `nodes` table is left to create_all (final schema).
    On failure the transaction is rolled back, an error without row contents is
    logged and the exception is re-raised.
    """
    target = target or engine
    # AUTOCOMMIT hands transaction control to explicit BEGIN/COMMIT, which makes
    # SQLite DDL transactional (pysqlite's implicit mode would commit before DDL).
    with target.connect().execution_options(isolation_level="AUTOCOMMIT") as conn:
        if not _has_table(conn, "nodes"):
            return
        conn.exec_driver_sql("BEGIN IMMEDIATE")
        try:
            node_cols = _columns(conn, "nodes")
            if "vllm_safe_to_use" not in node_cols:
                conn.exec_driver_sql(
                    "ALTER TABLE nodes ADD COLUMN vllm_safe_to_use BOOLEAN NOT NULL DEFAULT 0"
                )
            if "vllm_security_json" not in node_cols:
                conn.exec_driver_sql(
                    "ALTER TABLE nodes ADD COLUMN vllm_security_json TEXT NOT NULL DEFAULT '{}'"
                )
            if _has_table(conn, "node_models"):
                if "runtime" not in _columns(conn, "node_models"):
                    conn.exec_driver_sql(
                        "ALTER TABLE node_models ADD COLUMN runtime VARCHAR NOT NULL DEFAULT 'ollama'"
                    )
                if _has_legacy_unique(conn, "node_models"):
                    _rebuild_node_models(conn)
            conn.exec_driver_sql("COMMIT")
        except Exception as exc:
            try:
                conn.exec_driver_sql("ROLLBACK")
            except Exception:  # pragma: no cover - connection already closed
                pass
            logger.error("database migration failed: %s", type(exc).__name__)
            raise


def init_db():
    from server.legacy import models_orm  # noqa
    migrate(engine)
    Base.metadata.create_all(bind=engine)
