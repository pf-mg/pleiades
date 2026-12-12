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

import ipaddress
import json
import os
import secrets
import subprocess
import sys

from e2e_common import (
    E2E_ENV_FILE,
    KEY_VARIABLE,
    ROOT,
    WEB_ADDRESS_VARIABLE,
    WEB_NAME,
    WEB_URL_VARIABLE,
    read_env_file,
)

BASE = ROOT / "deploy" / "docker-compose.yml"
OVERRIDE = ROOT / "deploy" / "docker-compose.e2e.yml"
ADDRESSES_VARIABLE = "PLEIADES_E2E_CLIENT_ADDRESSES"


def compose(*args: str, override: bool, env: dict[str, str] | None = None) -> None:
    """Run compose with the values of ``deploy/.env``, which win over the same names in the shell of the caller."""
    files = ["-f", str(BASE)] + (["-f", str(OVERRIDE)] if override else [])
    pinned = {"PLEIADES_ROCKET_WEB_SERVICE_KEY": "", "PLEIADES_ROCKET_WEB_ADDRESSES": ""}
    environment = {**os.environ, **pinned, **read_env_file(ROOT / "deploy" / ".env"), **(env or {})}
    subprocess.run(["docker", "compose", *files, *args], check=True, env=environment, cwd=ROOT / "deploy")


def network_gateway() -> str:
    """Address of the host on the compose network, which is where a request from this machine appears to come from."""
    out = subprocess.run(
        ["docker", "network", "inspect", "pleiades"], check=True, capture_output=True, text=True
    ).stdout
    configs = json.loads(out)[0]["IPAM"]["Config"]
    return configs[0]["Gateway"]


def web_address() -> str:
    """Fixed address on the compose network for the throwaway Rocket Web of ``scripts/e2e-rocket-clients.py``."""
    out = subprocess.run(
        ["docker", "network", "inspect", "pleiades"], check=True, capture_output=True, text=True
    ).stdout
    subnet = ipaddress.ip_network(json.loads(out)[0]["IPAM"]["Config"][0]["Subnet"])
    return str(subnet.broadcast_address - 4)


def up() -> None:
    key = secrets.token_urlsafe(32)
    web = web_address()
    addresses = f"{network_gateway()},{web}"
    web_url = f"http://{WEB_NAME}:8080"
    E2E_ENV_FILE.write_text(
        f"{KEY_VARIABLE}={key}\n{ADDRESSES_VARIABLE}={addresses}\n{WEB_URL_VARIABLE}={web_url}\n{WEB_ADDRESS_VARIABLE}={web}\n",
        encoding="utf-8",
    )
    compose(
        "up", "-d", "--build", "--no-deps", "--force-recreate", "gateway", override=True,
        env={KEY_VARIABLE: key, ADDRESSES_VARIABLE: addresses, WEB_URL_VARIABLE: web_url},
    )
    print(f"gateway recreated with the e2e override (client addresses {addresses}); key kept in {E2E_ENV_FILE.name}")


def down() -> None:
    E2E_ENV_FILE.unlink(missing_ok=True)
    compose("up", "-d", "--build", "--no-deps", "--force-recreate", "gateway", override=False)
    print("gateway recreated without the e2e override")


if __name__ == "__main__":
    if len(sys.argv) != 2 or sys.argv[1] not in ("up", "down"):
        raise SystemExit("usage: e2e-stack.py up|down")
    up() if sys.argv[1] == "up" else down()
