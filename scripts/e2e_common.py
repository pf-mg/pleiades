"""Shared helpers of the end-to-end scripts: where the generated service key is kept."""

from __future__ import annotations

import os
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
E2E_ENV_FILE = ROOT / "deploy" / ".env.e2e"
KEY_VARIABLE = "PLEIADES_E2E_SERVICE_KEY"
WEB_URL_VARIABLE = "PLEIADES_E2E_ROCKET_WEB_URL"
WEB_ADDRESS_VARIABLE = "PLEIADES_E2E_ROCKET_WEB_ADDRESS"
WEB_NAME = "rocket-web-e2e"
# The gateway refuses a clear-text PLEIADES_ROCKET_WEB_URL that is not loopback (server/boot.py), so it reaches the
# throwaway Rocket Web through a forwarder that listens on its own loopback (see scripts/e2e-rocket-clients.py).
WEB_FORWARD_PORT = 18080
WEB_FORWARD_URL = f"http://127.0.0.1:{WEB_FORWARD_PORT}"


def read_env_file(path: Path) -> dict[str, str]:
    if not path.exists():
        return {}
    values = {}
    for line in path.read_text(encoding="utf-8").splitlines():
        if "=" in line and not line.lstrip().startswith("#"):
            key, _, value = line.partition("=")
            values[key.strip()] = value.strip().strip('"').strip("'")
    return values


def wait_for_stack(timeout: float = 180.0) -> None:
    """Wait until the client, worker and admin ports answer without a gateway error (a 5xx from the proxy)."""
    import time  # noqa: PLC0415

    import httpx  # noqa: PLC0415

    env = read_env_file(ROOT / "deploy" / ".env")
    targets = {
        "client": f"http://localhost:{env.get('PLEIADES_PORT', '4000')}",
        "worker": f"http://localhost:{env.get('PLEIADES_WORKER_PORT', '4001')}",
        "admin": f"https://localhost:{env.get('PLEIADES_ADMIN_PORT', '4443')}",
    }
    deadline = time.monotonic() + timeout
    pending = dict(targets)
    while pending:
        for name, base in list(pending.items()):
            try:
                reply = httpx.get(f"{base}/health/liveliness", verify=False, timeout=5)
            except httpx.HTTPError:
                continue
            if reply.status_code < 500:
                del pending[name]
        if not pending:
            return
        if time.monotonic() > deadline:
            raise SystemExit(f"stack not healthy, still waiting for: {', '.join(pending)}")
        time.sleep(2)


def service_key() -> str:
    """The key from the environment, or the one ``e2e-stack.py up`` generated."""
    key = os.environ.get(KEY_VARIABLE) or read_env_file(E2E_ENV_FILE).get(KEY_VARIABLE)
    if not key:
        raise SystemExit("no service key: run scripts/e2e-stack.py up first")
    return key
