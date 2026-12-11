"""Start or reset the local stack for the end-to-end checks (scripts/e2e-*.py).

``up`` generates a service key, finds the address the gateway sees for requests from this machine, keeps both in
``deploy/.env.e2e`` (ignored by Git) and recreates the gateway with ``deploy/docker-compose.e2e.yml`` added to
``deploy/docker-compose.yml``. ``down`` removes the file and recreates the gateway with the normal compose file, so
the gateway no longer accepts the generated key.

    uv run --no-project python scripts/e2e-stack.py up
    uv run --no-project python scripts/e2e-stack.py down

It only touches the compose project ``pleiades``.
"""

from __future__ import annotations

import json
import secrets
import subprocess
import sys

from e2e_common import E2E_ENV_FILE, KEY_VARIABLE, ROOT

BASE = ROOT / "deploy" / "docker-compose.yml"
OVERRIDE = ROOT / "deploy" / "docker-compose.e2e.yml"
ADDRESSES_VARIABLE = "PLEIADES_E2E_CLIENT_ADDRESSES"


def compose(*args: str, override: bool, env: dict[str, str] | None = None) -> None:
    files = ["-f", str(BASE)] + (["-f", str(OVERRIDE)] if override else [])
    environment = None
    if env:
        import os  # noqa: PLC0415

        environment = {**os.environ, **env}
    subprocess.run(["docker", "compose", *files, *args], check=True, env=environment, cwd=ROOT / "deploy")


def network_gateway() -> str:
    """Address of the host on the compose network, which is where a request from this machine appears to come from."""
    out = subprocess.run(
        ["docker", "network", "inspect", "pleiades"], check=True, capture_output=True, text=True
    ).stdout
    configs = json.loads(out)[0]["IPAM"]["Config"]
    return configs[0]["Gateway"]


def up() -> None:
    key = secrets.token_urlsafe(32)
    addresses = network_gateway()
    E2E_ENV_FILE.write_text(f"{KEY_VARIABLE}={key}\n{ADDRESSES_VARIABLE}={addresses}\n", encoding="utf-8")
    compose("up", "-d", "--build", "--no-deps", "--force-recreate", "gateway", override=True, env={KEY_VARIABLE: key, ADDRESSES_VARIABLE: addresses})
    print(f"gateway recreated with the e2e override (client address {addresses}); key kept in {E2E_ENV_FILE.name}")


def down() -> None:
    E2E_ENV_FILE.unlink(missing_ok=True)
    compose("up", "-d", "--build", "--no-deps", "--force-recreate", "gateway", override=False)
    print("gateway recreated without the e2e override")


if __name__ == "__main__":
    if len(sys.argv) != 2 or sys.argv[1] not in ("up", "down"):
        raise SystemExit("usage: e2e-stack.py up|down")
    up() if sys.argv[1] == "up" else down()
