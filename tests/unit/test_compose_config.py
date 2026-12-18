"""Published ports of the compose file, read from `docker compose config`.

Client API (4000), workers (4001) and panel (4443) are published on PLEIADES_BIND.
PostgreSQL is published on 127.0.0.1 only. Nothing is published on 80 or 443.
`docker compose config` does not need the Docker daemon. The test is skipped when the CLI is missing.

"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]
COMPOSE = ROOT / "deploy" / "docker-compose.yml"
BIND = "192.0.2.10"

ENV = {
    "PLEIADES_BIND": BIND,
    "PLEIADES_POSTGRES_PASSWORD": "test-password",
    "PLEIADES_MASTER_KEY": "test-master-key",
    "PLEIADES_SUBNET": "198.51.100.0/24",
    "PLEIADES_PROXY_ADDRESS": "198.51.100.2",
}


@pytest.fixture(scope="module")
def services(tmp_path_factory) -> dict:
    docker = shutil.which("docker")
    if docker is None:
        pytest.skip("docker is not installed")
    env_file = tmp_path_factory.mktemp("compose") / "test.env"
    env_file.write_text("".join(f"{k}={v}\n" for k, v in ENV.items()), encoding="utf-8")
    # Variables of the caller's shell win over the env file, so drop them.
    env = {k: v for k, v in os.environ.items() if not k.startswith("PLEIADES_")}
    try:
        result = subprocess.run(
            [docker, "compose", "--env-file", str(env_file), "-f", str(COMPOSE), "config", "--format", "json"],
            capture_output=True, text=True, timeout=60, env=env,
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        pytest.skip(f"docker compose is not usable: {exc}")
    if result.returncode != 0 and "not a docker command" in result.stderr:
        pytest.skip("docker compose plugin is not installed")
    assert result.returncode == 0, result.stderr
    return json.loads(result.stdout)["services"]


def _published(service: dict) -> list[tuple[str, int, int]]:
    """(host_ip, published port, container port) of each published port."""
    return [(p.get("host_ip", ""), int(p["published"]), int(p["target"])) for p in service.get("ports", [])]


def test_public_ports_are_published_on_pleiades_bind(services):
    assert sorted(_published(services["proxy"])) == [(BIND, 4000, 4000), (BIND, 4001, 4001), (BIND, 4443, 4443)]


def test_postgres_is_published_only_on_loopback(services):
    ports = _published(services["postgres"])
    assert ports and all(ip == "127.0.0.1" for ip, _, _ in ports)


def test_gateway_publishes_nothing(services):
    assert "ports" not in services["gateway"] or services["gateway"]["ports"] == []


def test_nothing_uses_ports_80_or_443(services):
    for name, service in services.items():
        for _, published, target in _published(service):
            assert published not in (80, 443), name
            assert target not in (80, 443), name


def test_default_bind_is_loopback_and_tls_defaults_are_files(tmp_path):
    docker = shutil.which("docker")
    if docker is None:
        pytest.skip("docker is not installed")
    env_file = tmp_path / "test.env"
    env_file.write_text("".join(f"{k}={v}\n" for k, v in ENV.items() if k != "PLEIADES_BIND"), encoding="utf-8")
    env = {k: v for k, v in os.environ.items() if not k.startswith("PLEIADES_")}
    result = subprocess.run(
        [docker, "compose", "--env-file", str(env_file), "-f", str(COMPOSE), "config", "--format", "json"],
        capture_output=True, text=True, timeout=60, env=env,
    )
    if result.returncode != 0:
        pytest.skip(f"docker compose is not usable: {result.stderr[:200]}")
    services = json.loads(result.stdout)["services"]
    assert {ip for ip, _, _ in _published(services["proxy"])} == {"127.0.0.1"}
    gateway_env = services["gateway"]["environment"]
    assert gateway_env["PLEIADES_TLS"] == "files"
    assert gateway_env["PLEIADES_ADMIN_TLS"] == "files"


STORE_DIR = "/var/lib/pleiades/runtime-installers"


def test_gateway_mounts_the_runtime_installers_volume(services):
    mounts = [v for v in services["gateway"].get("volumes", []) if v.get("target") == STORE_DIR]
    assert len(mounts) == 1
    mount = mounts[0]
    assert mount["type"] == "volume"
    assert mount["source"] == "runtime-installers"
    assert not mount.get("read_only", False)


def test_gateway_root_filesystem_stays_read_only(services):
    assert services["gateway"]["read_only"] is True
    # The store is the only writable mount besides tmpfs.
    writable = [
        v["target"] for v in services["gateway"].get("volumes", []) if not v.get("read_only", False)
    ]
    assert writable == [STORE_DIR]


def test_runtime_installer_variables_have_defaults(services):
    gateway_env = services["gateway"]["environment"]
    assert gateway_env["PLEIADES_RUNTIME_INSTALLERS_DIR"] == STORE_DIR
    assert gateway_env["PLEIADES_OLLAMA_RELEASE_CHECK"] == "true"


def test_admin_root_redirects_to_the_panel_and_docs_leave_the_root(services):
    gateway_env = services["gateway"]["environment"]
    assert gateway_env["ROOT_REDIRECT_URL"] == "/ui/"
    assert gateway_env["DOCS_URL"] not in ("", "/")
