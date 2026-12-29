"""Every variable the gateway code reads must reach the container.

The gateway container receives only what ``deploy/docker-compose.yml`` lists under ``environment`` for the
``gateway`` service. A variable read by the code but missing there silently keeps its built-in value, whatever
the operator writes in ``deploy/.env`` (this happened with ``PLEIADES_AUTO_UPDATE``).

The test reads the literal names the code asks the environment for, and fails for a name that is neither in the
compose block nor in ``NOT_PASSED`` below. It also requires the name in ``deploy/.env.example`` and in
``docs/operations.md``, with the exceptions of ``NOT_DOCUMENTED``. It needs no Docker.
"""
from __future__ import annotations

import re
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
COMPOSE = ROOT / "deploy" / "docker-compose.yml"
ENV_EXAMPLE = ROOT / "deploy" / ".env.example"
OPERATIONS = ROOT / "docs" / "operations.md"

# Code that reads the gateway environment: the Pleiades server and the Pleiades edits inside the LiteLLM tree.
SOURCES = (ROOT / "server", ROOT / "gateway" / "litellm" / "proxy" / "discovery_endpoints" / "ui_discovery_endpoints.py")

# Read by the code and deliberately NOT passed on. Each entry says why. Add a name here only with a reason.
NOT_PASSED = {
    "PLEIADES_TLS_DIR": "host folder in the compose file (a volume source); inside the container it is fixed at "
    "/etc/rocket-platform/tls, which is the mount point and the default of the code",
    "PLEIADES_CURATED_MODELS_FILE": "path of a file inside the container; the image has no volume for it, so a "
    "value from the host would point at nothing",
    "PLEIADES_WORKER_BUNDLES_DIR": "path inside the image (/app/worker-bundles), where the bundles are baked in",
    "LITELLM_MASTER_KEY": "derived from PLEIADES_MASTER_KEY by server/boot.py",
}

# Passed on, but set by the compose file from another variable or to a fixed value, so they have no line of their own
# in deploy/.env.example.
NOT_DOCUMENTED = {
    "DATABASE_URL": "built by the compose file from the PostgreSQL password",
    "PLEIADES_TRUSTED_PROXY": "set from PLEIADES_PROXY_ADDRESS",
    "PLEIADES_GATEWAY_BIND": "fixed by the compose file",
    "PLEIADES_GATEWAY_CLIENT_PORT": "fixed by the compose file",
    "PLEIADES_GATEWAY_WORKER_PORT": "fixed by the compose file",
    "PLEIADES_GATEWAY_ADMIN_PORT": "fixed by the compose file",
}

_QUOTED = re.compile(r"""["'](PLEIADES_[A-Z0-9_]+)["']""")
_ENV_CALL = re.compile(r"""\b(?:environ|env)(?:\.get|\.setdefault|\.pop)?\(\s*["']([A-Z][A-Z0-9_]+)["']""")


def _read_names() -> dict[str, str]:
    """Name of each variable the code reads -> one file that reads it."""
    found: dict[str, str] = {}
    for base in SOURCES:
        for path in sorted([base] if base.is_file() else base.rglob("*.py")):
            if "__pycache__" in path.parts:
                continue
            text = path.read_text(encoding="utf-8")
            for name in _QUOTED.findall(text) + _ENV_CALL.findall(text):
                found.setdefault(name, path.relative_to(ROOT).as_posix())
    return found


def _gateway_environment() -> set[str]:
    lines = COMPOSE.read_text(encoding="utf-8").splitlines()
    start = next(i for i, line in enumerate(lines) if line == "  gateway:")
    names: set[str] = set()
    in_env = False
    for line in lines[start + 1 :]:
        if line.startswith("  ") and not line.startswith("   ") and line.strip():
            break  # next service
        if line == "    environment:":
            in_env = True
            continue
        if in_env:
            if line.startswith("    ") and not line.startswith("      ") and line.strip():
                break  # next key of the service
            match = re.match(r"^      ([A-Z][A-Z0-9_]*):", line)
            if match:
                names.add(match.group(1))
    return names


def test_scan_finds_the_known_variables():
    names = _read_names()
    for expected in ("PLEIADES_AUTO_UPDATE", "PLEIADES_MASTER_KEY", "PLEIADES_SSO_ISSUER", "DATABASE_URL"):
        assert expected in names


def test_every_variable_the_gateway_reads_reaches_the_container():
    passed = _gateway_environment()
    assert "PLEIADES_MASTER_KEY" in passed
    missing = {
        name: path for name, path in sorted(_read_names().items()) if name not in passed and name not in NOT_PASSED
    }
    assert not missing, (
        "read by the code but not under gateway.environment in deploy/docker-compose.yml "
        f"(add 'NAME: ${{NAME:-default}}', or list it in NOT_PASSED with a reason): {missing}"
    )


def test_exceptions_are_still_needed():
    names = _read_names()
    passed = _gateway_environment()
    for name in NOT_PASSED:
        assert name in names, f"{name} is no longer read by the code; remove it from NOT_PASSED"
        assert name not in passed or name == "LITELLM_MASTER_KEY" or name == "PLEIADES_TLS_DIR", (
            f"{name} is passed on; remove it from NOT_PASSED"
        )
    for name in NOT_DOCUMENTED:
        assert name in names, f"{name} is no longer read by the code; remove it from NOT_DOCUMENTED"


def test_every_passed_variable_is_in_the_env_example_and_in_operations():
    example = ENV_EXAMPLE.read_text(encoding="utf-8")
    operations = OPERATIONS.read_text(encoding="utf-8")
    problems = []
    for name in sorted(_read_names()):
        if name in NOT_PASSED or name in NOT_DOCUMENTED:
            continue
        if not re.search(rf"^#?\s*{name}=", example, re.MULTILINE):
            problems.append(f"{name}: no line in deploy/.env.example")
        if name not in operations:
            problems.append(f"{name}: not in docs/operations.md")
    assert not problems, problems
