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
