import atexit
import os
import shutil
import tempfile
from pathlib import Path

# Import roots (`server` from the repository root, `cli` and `runtimes` from
# `worker/`) come from `pythonpath` in pytest.ini.
# Credentials and DB path are forced (not setdefault) so a shell with real or
# stale values cannot change test outcomes or point tests at a real database.
# One throwaway directory per pytest process (safe for parallel runs); nothing
# is written under data/. Set before any test imports `server`.
_DB_DIR = tempfile.mkdtemp(prefix="pleiades-test-")
atexit.register(shutil.rmtree, _DB_DIR, ignore_errors=True)
os.environ["PLEIADES_DB_PATH"] = str(Path(_DB_DIR) / "test-pleiades.db")
os.environ["PLEIADES_SERVER_SECRET"] = "test-secret"
os.environ["PLEIADES_ADMIN_API_KEY"] = "demo-admin-key"
os.environ["PLEIADES_WORKER_TOKEN"] = "demo-worker-token"
# Legacy names must not leak in from the shell and shadow the new ones.
for _legacy in ("PLEIADES_NODE_TOKEN", "NODE_NAME"):
    os.environ.pop(_legacy, None)


# --- throwaway PostgreSQL database, shared by the integration tests and the audit tests ---

import uuid  # noqa: E402
from urllib.parse import quote  # noqa: E402

import pytest  # noqa: E402

ENV_FILE = Path(__file__).resolve().parents[1] / "deploy" / ".env"


def _admin_url() -> str:
    if not ENV_FILE.exists():
        pytest.skip("deploy/.env not found")
    values = {}
    for line in ENV_FILE.read_text(encoding="utf-8").splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            key, _, value = line.partition("=")
            values[key.strip()] = value.strip().strip('"').strip("'")
    if not values.get("PLEIADES_POSTGRES_PASSWORD"):
        pytest.skip("no database password in deploy/.env")
    port = values.get("PLEIADES_POSTGRES_PORT", "4002")
    return f"postgresql://pleiades:{quote(values['PLEIADES_POSTGRES_PASSWORD'])}@127.0.0.1:{port}"


@pytest.fixture()
def database_url():
    pytest.importorskip("sqlalchemy")
    from sqlalchemy import create_engine, text  # noqa: PLC0415
    from sqlalchemy.exc import DBAPIError  # noqa: PLC0415

    from server.database import sqlalchemy_url  # noqa: PLC0415

    base = _admin_url()
    name = f"pleiades_test_{uuid.uuid4().hex[:8]}"
    admin = create_engine(sqlalchemy_url(f"{base}/postgres"), isolation_level="AUTOCOMMIT")
    try:
        with admin.connect() as conn:
            conn.execute(text(f'CREATE DATABASE "{name}"'))
    except DBAPIError:
        pytest.skip("local PostgreSQL is not available")
    try:
        yield f"{base}/{name}"
    finally:
        with admin.connect() as conn:
            conn.execute(text(f'DROP DATABASE IF EXISTS "{name}" WITH (FORCE)'))
        admin.dispose()
