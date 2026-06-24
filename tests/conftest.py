import os
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "pleiades-server"))
os.environ.setdefault("PLEIADES_DB_PATH", str(ROOT / "data" / "test-pleiades.db"))
os.environ.setdefault("PLEIADES_SERVER_SECRET", "test-secret")
os.environ.setdefault("PLEIADES_ADMIN_API_KEY", "demo-admin-key")
os.environ.setdefault("PLEIADES_NODE_TOKEN", "demo-node-token")
