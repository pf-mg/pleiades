import atexit
import os
import shutil
import tempfile
import sys
from pathlib import Path

# Server and Worker both expose a top-level `app` package, so only the Server
# path is added here. Worker tests (tests/worker) insert `pleiades-worker`
# themselves after clearing `app` from sys.modules.
ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "pleiades-server"))
# Credentials and DB path are forced (not setdefault) so a shell with real or
# stale values cannot change test outcomes or point tests at a real database.
# One throwaway directory per pytest process (safe for parallel runs); nothing
# is written under data/. Set before any test imports `app`.
_DB_DIR = tempfile.mkdtemp(prefix="pleiades-test-")
atexit.register(shutil.rmtree, _DB_DIR, ignore_errors=True)
os.environ["PLEIADES_DB_PATH"] = str(Path(_DB_DIR) / "test-pleiades.db")
os.environ["PLEIADES_SERVER_SECRET"] = "test-secret"
os.environ["PLEIADES_ADMIN_API_KEY"] = "demo-admin-key"
os.environ["PLEIADES_WORKER_TOKEN"] = "demo-worker-token"
# Legacy names must not leak in from the shell and shadow the new ones.
for _legacy in ("PLEIADES_NODE_TOKEN", "NODE_NAME"):
    os.environ.pop(_legacy, None)
