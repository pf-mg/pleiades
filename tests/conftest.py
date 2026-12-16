import atexit
import os
import shutil
import tempfile
from pathlib import Path

# Import roots (`server` from the repository root, `cli` and `runtimes` from
# `worker/`) come from `pythonpath` in pytest.ini.
# --- throwaway PostgreSQL database, shared by the integration tests and the audit tests ---

import uuid  # noqa: E402
from urllib.parse import quote  # noqa: E402

import pytest  # noqa: E402

ENV_FILE = Path(__file__).resolve().parents[1] / "deploy" / ".env"


def _admin_url() -> str:
    # Optional override, e.g. postgresql://user:pass@127.0.0.1:5544 (no database name): a throwaway server.
    override = os.environ.get("PLEIADES_TEST_POSTGRES_URL", "").strip().rstrip("/")
    if override:
        return override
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


@pytest.fixture(scope="session")
def image_ui_dir(tmp_path_factory):
    """Static panel files served by ``pleiades-gateway:1.0.0``, copied out once per session (skips without Docker/image)."""
    import shutil  # noqa: PLC0415
    import subprocess  # noqa: PLC0415

    image = "pleiades-gateway:1.0.0"
    if shutil.which("docker") is None:
        pytest.skip("docker not available")
    if subprocess.run(["docker", "image", "inspect", image], capture_output=True, check=False, timeout=60).returncode != 0:
        pytest.skip(f"image {image} not built")
    target = tmp_path_factory.mktemp("image-ui")
    container = subprocess.run(["docker", "create", image], capture_output=True, text=True, check=True, timeout=120).stdout.strip()
    try:
        subprocess.run(["docker", "cp", f"{container}:/var/lib/litellm/ui/.", str(target)], check=True, capture_output=True, timeout=300)
    finally:
        subprocess.run(["docker", "rm", container], capture_output=True, check=False, timeout=60)
    assert (target / "index.html").is_file()
    return target
