#!/usr/bin/env python3
"""Rotate the Pleiades Worker_Token and Admin_Key on the production server.

The worker token variable is PLEIADES_WORKER_TOKEN (new name) or
PLEIADES_NODE_TOKEN (legacy name, still used by older servers). The script
detects which one the server .env uses and writes that same name on the server
and in the local .env, so it works against both versions.

Structure (subcommands are added by later tasks):

    generate   Check that credential generation works (prints no values).
    discover   Read-only SSH discovery of the restart mechanism (task 2.4).
    apply      Confirmed rotation with backup and restore (task 2.5).

Security rules enforced by this module:
    * Credential values are never printed, logged or put in exception text.
      Output uses placeholders such as "Worker_Token rotated (hidden)".
    * SSH settings are read from the local .env file
      (PLEIADES_SERVER_IP, PLEIADES_SSH_USER, PLEIADES_SSH_PASSWORD).
      Their values are never echoed; only variable names are reported.

Dependency for tasks 2.4 / 2.5 (scripts/requirements-tools.txt, installed in the uv .venv):
    paramiko
"""

from __future__ import annotations

import argparse
import re
import secrets
import sys
from pathlib import Path
from typing import Callable, Dict, Iterable, List, Optional

REPO_ROOT = Path(__file__).resolve().parent.parent
LOCAL_ENV_FILE = REPO_ROOT / ".env"

SSH_ENV_VARS = (
    "PLEIADES_SERVER_IP",
    "PLEIADES_SSH_USER",
    "PLEIADES_SSH_PASSWORD",
)

# Placeholders used in every message that refers to a credential.
WORKER_TOKEN_PLACEHOLDER = "Worker_Token rotated (hidden)"
ADMIN_KEY_PLACEHOLDER = "Admin_Key rotated (hidden)"
SSH_PASSWORD_PLACEHOLDER = "<SSH_PASSWORD>"


class RotationError(Exception):
    """Error whose message is guaranteed to carry no credential values."""


def generate_credential() -> str:
    """Return a hex credential with 32 bytes of entropy (64 characters)."""
    return secrets.token_hex(32)


def parse_env_text(text: str) -> Dict[str, str]:
    """Parse KEY=VALUE lines. Ignores comments and blank lines."""
    values: Dict[str, str] = {}
    for raw in text.splitlines():
        line = raw.strip()
        if not line or line.startswith("#"):
            continue
        if line.startswith("export "):
            line = line[len("export "):].lstrip()
        if "=" not in line:
            continue
        key, _, value = line.partition("=")
        value = value.strip()
        if len(value) >= 2 and value[0] == value[-1] and value[0] in ("'", '"'):
            value = value[1:-1]
        values[key.strip()] = value
    return values


def load_ssh_settings(env_path: Path = LOCAL_ENV_FILE) -> Dict[str, str]:
    """Read the SSH settings from the local env file.

    Raises RotationError naming only the missing variables, never values.
    """
    try:
        text = env_path.read_text(encoding="utf-8")
    except OSError:
        raise RotationError("Local env file could not be read.") from None
    parsed = parse_env_text(text)
    missing = [name for name in SSH_ENV_VARS if not parsed.get(name)]
    if missing:
        raise RotationError(
            "Missing variables in local env file: " + ", ".join(missing)
        )
    return {name: parsed[name] for name in SSH_ENV_VARS}


def cmd_generate(_args: argparse.Namespace) -> int:
    """Self-check: generate credentials without displaying them."""
    worker_token = generate_credential()
    admin_key = generate_credential()
    if len(worker_token) != 64 or len(admin_key) != 64 or worker_token == admin_key:
        print("Credential generation check failed.", file=sys.stderr)
        return 1
    print(WORKER_TOKEN_PLACEHOLDER)
    print(ADMIN_KEY_PLACEHOLDER)
    return 0


def cmd_check_env(_args: argparse.Namespace) -> int:
    """Report whether the SSH variables are present (names only)."""
    settings = load_ssh_settings()
    for name in SSH_ENV_VARS:
        print(f"{name}: set" if settings.get(name) else f"{name}: missing")
    return 0


REMOTE_DIR = "/home/vps/pleiades-v0"

# Credential-looking keys: values after "=" or ":" are masked in remote output.
_SENSITIVE_LINE = re.compile(
    r"(?i)^(\s*(?:export\s+|-\s+)?[\"']?[A-Za-z0-9_.-]*"
    r"(?:KEY|TOKEN|PASSWORD|PASSWD|SECRET)[A-Za-z0-9_.-]*[\"']?\s*[=:])\s*(\S.*)$"
)

# Read-only probes. None of them prints a value from a server env file.
_ENV_NAMES_CMD = (
    "for f in .env .env.production; do [ -f \"$f\" ] && echo \"== $f\" && "
    "awk -F= '/^[[:space:]]*(export[[:space:]]+)?[A-Za-z_][A-Za-z0-9_]*=/"
    "{k=$1; sub(/^[[:space:]]*(export[[:space:]]+)?/,\"\",k); "
    "v=substr($0,index($0,\"=\")+1); print k\": \"(v==\"\"?\"empty\":\"set\")}' \"$f\"; done; true"
)

DISCOVER_PROBES = (
    ("Directory listing", f"ls -la {REMOTE_DIR}"),
    ("Env variable names (.env files)", f"cd {REMOTE_DIR} && {_ENV_NAMES_CMD}"),
    ("docker-compose.yml", f"cd {REMOTE_DIR} && for f in docker-compose.yml docker-compose.yaml compose.yml; do [ -f \"$f\" ] && echo \"== $f\" && cat \"$f\"; done; true"),
    ("Start/stop scripts", f"cd {REMOTE_DIR} && for f in scripts/start-server.sh start-server.sh scripts/stop.sh; do [ -f \"$f\" ] && echo \"== $f\" && cat \"$f\"; done; true"),
    ("systemd units mentioning pleiades", "systemctl list-unit-files --no-pager 2>/dev/null | grep -i pleiades; true"),
    ("systemd unit files (names)", "ls /etc/systemd/system 2>/dev/null | grep -i pleiades; true"),
    ("Running containers", "docker ps --format 'table {{.Names}}\\t{{.Image}}\\t{{.Status}}\\t{{.Ports}}' 2>&1"),
    ("Health check", "curl -s -m 5 -o /dev/null -w 'GET http://127.0.0.1:8000/health -> HTTP %{http_code}\\n' http://127.0.0.1:8000/health 2>&1; true"),
)


def redact_output(text: str, secrets_to_hide: Iterable[str] = ()) -> str:
    """Mask credential-looking values and any known secret in remote output."""
    lines = []
    for line in text.splitlines():
        m = _SENSITIVE_LINE.match(line)
        if m:
            line = f"{m.group(1)} <hidden>"
        lines.append(line)
    out = "\n".join(lines)
    for secret in secrets_to_hide:
        if secret:
            out = out.replace(secret, "<hidden>")
    return out


def infer_restart_mechanism(probe_output: Dict[str, str]) -> str:
    """Pick the restart command from the discovery output (design step 2)."""
    if probe_output.get("docker-compose.yml", "").strip():
        # `docker compose restart` does not re-read env_file; recreate instead.
        return f"cd {REMOTE_DIR} && docker compose up -d --force-recreate --no-deps pleiades-server"
    if probe_output.get("systemd units mentioning pleiades", "").strip():
        unit = probe_output["systemd units mentioning pleiades"].split()[0]
        return f"systemctl restart {unit}"
    if "start-server.sh" in probe_output.get("Start/stop scripts", ""):
        return f"cd {REMOTE_DIR} && bash scripts/start-server.sh"
    return "(none discovered)"


def open_ssh(settings: Dict[str, str]):
    """Open a paramiko SSH connection. Errors never carry the password."""
    try:
        import paramiko
    except ImportError:
        raise RotationError(
            "paramiko is missing. Run: uv pip install -r scripts/requirements-tools.txt"
        ) from None
    client = paramiko.SSHClient()
    client.load_system_host_keys()
    client.set_missing_host_key_policy(paramiko.AutoAddPolicy())
    try:
        client.connect(
            settings["PLEIADES_SERVER_IP"],
            username=settings["PLEIADES_SSH_USER"],
            password=settings["PLEIADES_SSH_PASSWORD"],
            timeout=15,
            look_for_keys=False,
            allow_agent=False,
        )
    except Exception as exc:
        raise RotationError(f"SSH connection failed ({type(exc).__name__}).") from None
    return client


def cmd_discover(_args: argparse.Namespace) -> int:
    """Read-only discovery of the restart mechanism. Writes nothing remotely."""
    settings = load_ssh_settings()
    hide = [settings["PLEIADES_SSH_PASSWORD"]]
    client = open_ssh(settings)
    results: Dict[str, str] = {}
    try:
        for title, command in DISCOVER_PROBES:
            _stdin, stdout, stderr = client.exec_command(command, timeout=30)
            text = stdout.read().decode("utf-8", "replace")
            err = stderr.read().decode("utf-8", "replace")
            results[title] = text
            print(f"### {title}")
            if title.startswith("Env variable names"):
                # Output is "NAME: set|empty" only; masking would hide the status.
                shown = redact_output(err, hide) + text
            else:
                shown = redact_output(text + err, hide)
            print(shown.rstrip() or "(empty)")
            print()
    finally:
        client.close()
    print("### Discovered restart command")
    print(infer_restart_mechanism(results))
    return 0

ADMIN_KEY_NAME = "PLEIADES_ADMIN_API_KEY"
# New name first. The legacy name is still what older servers read.
WORKER_TOKEN_NAMES = ("PLEIADES_WORKER_TOKEN", "PLEIADES_NODE_TOKEN")
ENV_KEYS = (ADMIN_KEY_NAME, *WORKER_TOKEN_NAMES)
SERVER_ENV_PATH = f"{REMOTE_DIR}/.env"
HEALTH_URL = "http://127.0.0.1:8000/health"
# /admin/nodes is served by both old and new servers (alias of /admin/workers).
ADMIN_PROBE_URL = "http://127.0.0.1:8000/admin/nodes"
HEALTH_RETRIES = 30
HEALTH_DELAY_SECONDS = 2.0


def _env_line_pattern(key: str) -> "re.Pattern[str]":
    return re.compile(r"^(\s*(?:export\s+)?)" + re.escape(key) + r"\s*=")


def replace_env_values(text: str, updates: Dict[str, str]) -> str:
    """Replace (or append) only the given KEY=VALUE lines; keep everything else.

    Line endings, comments, ordering and other variables are preserved.
    Every existing line for a key is rewritten; missing keys are appended.
    """
    lines = text.splitlines(keepends=True)
    eol = "\r\n" if any(l.endswith("\r\n") for l in lines) else "\n"
    seen = set()
    out: List[str] = []
    for line in lines:
        replaced = False
        for key, value in updates.items():
            m = _env_line_pattern(key).match(line)
            if m:
                ending = line[len(line.rstrip("\r\n")):]
                out.append(f"{m.group(1)}{key}={value}{ending}")
                seen.add(key)
                replaced = True
                break
        if not replaced:
            out.append(line)
    missing = [k for k in updates if k not in seen]
    if missing:
        if out and not out[-1].endswith("\n"):
            out[-1] += eol
        for key in missing:
            out.append(f"{key}={updates[key]}{eol}")
    return "".join(out)


def choose_token_name(server_text: str) -> str:
    """Pick the worker token variable name used by the server .env.

    Prefers the new name when present, then the legacy name. When the server
    has neither, the new name is used. Only names are inspected, never values.
    """
    parsed = parse_env_text(server_text)
    for name in WORKER_TOKEN_NAMES:
        if name in parsed:
            return name
    return WORKER_TOKEN_NAMES[0]


def token_updates(env_text: str, token_name: str, token: str) -> Dict[str, str]:
    """Lines to write for the worker token in one env file.

    Always writes `token_name`. Any other alias already present in the file is
    updated too, so a stale alias cannot take priority over the rotated value.
    """
    parsed = parse_env_text(env_text)
    names = [token_name] + [n for n in WORKER_TOKEN_NAMES if n != token_name and n in parsed]
    return {name: token for name in names}


def env_values(text: str, keys: Iterable[str]) -> Dict[str, str]:
    parsed = parse_env_text(text)
    return {k: parsed[k] for k in keys if parsed.get(k)}


class Remote:
    """Thin wrapper over an SSH client. Never prints command output."""

    def __init__(self, client, hide: Iterable[str] = ()):
        self.client = client
        self.hide = [h for h in hide if h]

    def run(self, command: str, stdin_data: Optional[str] = None, timeout: int = 60):
        """Return (exit_status, stdout). stderr is discarded to avoid leaks."""
        stdin, stdout, _stderr = self.client.exec_command(command, timeout=timeout)
        if stdin_data is not None:
            stdin.write(stdin_data)
            stdin.flush()
        try:
            stdin.channel.shutdown_write()
        except AttributeError:
            pass
        out = stdout.read()
        if isinstance(out, bytes):
            out = out.decode("utf-8", "replace")
        status = stdout.channel.recv_exit_status()
        return status, out

    def write_file(self, path: str, content: str) -> None:
        """Truncate-and-write in place so owner and mode are preserved."""
        status, _ = self.run(f"cat > {path}", stdin_data=content)
        if status != 0:
            raise RotationError("Writing a remote file failed.")


def compose_recreate_command() -> str:
    return f"cd {REMOTE_DIR} && docker compose up -d --force-recreate --no-deps pleiades-server"


def http_status_command(url: str, with_key: bool) -> str:
    """curl command printing only the HTTP status.

    When with_key is true the bearer header is read from stdin into a
    private (mode 600) temp file, so it never appears in argv or `ps`.
    """
    if not with_key:
        return f"curl -s -m 5 -o /dev/null -w '%{{http_code}}' {url}"
    return (
        "umask 077; f=$(mktemp) && cat > \"$f\" && "
        f"curl -s -m 10 -o /dev/null -w '%{{http_code}}' -K \"$f\" {url}; "
        "rc=$?; rm -f \"$f\"; exit $rc"
    )


def probe_key_status(remote: Remote, key: str) -> str:
    status, out = remote.run(
        http_status_command(ADMIN_PROBE_URL, True),
        stdin_data=f'header = "Authorization: Bearer {key}"\n',
    )
    return out.strip() if status == 0 else "error"


def wait_for_health(remote: Remote, retries: int = HEALTH_RETRIES,
                    delay: float = HEALTH_DELAY_SECONDS,
                    sleep: Callable[[float], None] = None) -> bool:
    import time
    sleeper = sleep or time.sleep
    for attempt in range(retries):
        status, out = remote.run(http_status_command(HEALTH_URL, False), timeout=15)
        if status == 0 and out.strip() == "200":
            return True
        if attempt < retries - 1:
            sleeper(delay)
    return False


def render_plan(timestamp: str) -> str:
    return "\n".join([
        "Rotation plan (no credential values are shown):",
        f"  1. SSH to the server; read {SERVER_ENV_PATH} (values are not printed).",
        f"  2. Back up: cp -p {SERVER_ENV_PATH} {SERVER_ENV_PATH}.bak.{timestamp}",
        f"  3. Rewrite only these lines in {SERVER_ENV_PATH}: {ADMIN_KEY_NAME} and the worker "
        f"token variable the server already uses ({' or '.join(WORKER_TOKEN_NAMES)}; "
        "the same name is written to the local .env)",
        f"  4. Recreate the server container: {compose_recreate_command()}",
        f"  5. Verify: GET {HEALTH_URL} (with retries); new admin key accepted and "
        f"old admin key rejected on GET {ADMIN_PROBE_URL} (HTTP status only).",
        f"  6. Write the same two variables to the local file {LOCAL_ENV_FILE}.",
        "  On any failure: restore the backup, recreate again, and report.",
        "  Not rotated (suggestion): PLEIADES_SERVER_SECRET and any other keys.",
    ])


def confirm(assume_yes: bool, stdin=None, input_fn: Callable[[str], str] = input) -> bool:
    """Require the operator to type exactly 'yes'. No TTY means refusal."""
    if assume_yes:
        return True
    stream = stdin if stdin is not None else sys.stdin
    if not stream.isatty():
        print("No interactive terminal; refusing without --yes.", file=sys.stderr)
        return False
    try:
        return input_fn("Type 'yes' to proceed: ").strip() == "yes"
    except EOFError:
        return False


def rollback(remote: Remote, backup_path: str) -> bool:
    """Restore the backup into .env (in place) and recreate the server."""
    try:
        status, _ = remote.run(f"cat {backup_path} > {SERVER_ENV_PATH}")
        if status != 0:
            return False
        status, _ = remote.run(compose_recreate_command(), timeout=300)
        return status == 0
    except Exception:
        return False


def perform_rotation(remote: Remote, admin_key: str, worker_token: str, timestamp: str,
                     local_env: Path, sleep: Callable[[float], None] = None,
                     retries: int = HEALTH_RETRIES) -> int:
    """Run the rotation over an open connection. Prints no credential values."""
    backup = f"{SERVER_ENV_PATH}.bak.{timestamp}"
    status, old_text = remote.run(f"cat {SERVER_ENV_PATH}")
    if status != 0:
        print("Error: could not read the server env file. Nothing was changed.", file=sys.stderr)
        return 1
    old_admin = env_values(old_text, ENV_KEYS).get(ADMIN_KEY_NAME)
    token_name = choose_token_name(old_text)
    new_values = {ADMIN_KEY_NAME: admin_key,
                  **token_updates(old_text, token_name, worker_token)}
    remote.hide.extend([old_admin or "", *new_values.values()])
    print(f"Worker token variable on the server: {token_name}")

    status, _ = remote.run(f"cp -p {SERVER_ENV_PATH} {backup}")
    if status != 0:
        print("Error: server backup failed. Nothing was changed.", file=sys.stderr)
        return 1
    print(f"Backup created: {backup}")

    failure = None
    try:
        new_text = replace_env_values(old_text, new_values)
        remote.write_file(SERVER_ENV_PATH, new_text)
        status, check = remote.run(f"cat {SERVER_ENV_PATH}")
        if status != 0 or check != new_text:
            raise RotationError("Server env file verification failed.")
        print("Server env file updated (values hidden).")

        status, _ = remote.run(compose_recreate_command(), timeout=300)
        if status != 0:
            raise RotationError("Container recreate failed.")
        print("pleiades-server recreated.")

        if not wait_for_health(remote, retries=retries, sleep=sleep):
            raise RotationError("Health check did not return 200.")
        print("Health check OK.")

        new_status = probe_key_status(remote, admin_key)
        if new_status != "200":
            raise RotationError(f"New admin key was not accepted (HTTP {new_status}).")
        print("New admin key accepted (HTTP 200).")
        if old_admin and old_admin != admin_key:
            old_status = probe_key_status(remote, old_admin)
            if old_status not in ("401", "403"):
                raise RotationError(f"Old admin key was not rejected (HTTP {old_status}).")
            print(f"Old admin key rejected (HTTP {old_status}).")
        else:
            print("Old admin key not available on the server; rejection check skipped.")

        write_local_env(local_env, admin_key, token_name, worker_token)
        print("Local .env updated (values hidden).")
    except RotationError as exc:
        failure = str(exc)
    except Exception as exc:
        failure = f"Unexpected failure ({type(exc).__name__})."

    if failure is None:
        print(WORKER_TOKEN_PLACEHOLDER)
        print(ADMIN_KEY_PLACEHOLDER)
        print("Suggestion: PLEIADES_SERVER_SECRET and other keys were not rotated.")
        return 0

    print(f"Rotation failed: {failure}", file=sys.stderr)
    if rollback(remote, backup):
        print("Backup restored and server recreated with the previous env file.", file=sys.stderr)
    else:
        print(f"Restore FAILED. Manual action needed: restore {backup} to "
              f"{SERVER_ENV_PATH} and recreate pleiades-server.", file=sys.stderr)
    return 1


def write_local_env(path: Path, admin_key: str, token_name: str, worker_token: str) -> None:
    """Replace or append the rotated keys in the local env file, keeping the rest.

    Uses the same worker token name as the server, and also refreshes any other
    worker token alias already present locally.
    """
    try:
        data = path.read_bytes().decode("utf-8") if path.exists() else ""
        updates = {ADMIN_KEY_NAME: admin_key, **token_updates(data, token_name, worker_token)}
        path.write_bytes(replace_env_values(data, updates).encode("utf-8"))
    except OSError:
        raise RotationError("Local env file could not be updated.") from None


def cmd_apply(args: argparse.Namespace) -> int:
    """Confirmed rotation with backup and restore."""
    import datetime
    timestamp = datetime.datetime.now().strftime("%Y%m%d%H%M%S")
    print(render_plan(timestamp))
    if getattr(args, "dry_run", False):
        print("Dry run: nothing was changed.")
        return 0
    if not confirm(getattr(args, "yes", False)):
        print("Not confirmed. Nothing was changed.")
        return 1
    settings = load_ssh_settings()
    admin_key = generate_credential()
    worker_token = generate_credential()
    client = open_ssh(settings)
    try:
        remote = Remote(client, hide=[settings["PLEIADES_SSH_PASSWORD"]])
        return perform_rotation(remote, admin_key, worker_token, timestamp, LOCAL_ENV_FILE)
    finally:
        client.close()


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        description="Rotate Pleiades credentials. No credential value is ever printed."
    )
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("generate", help="verify credential generation (no values shown)")
    sub.add_parser("check-env", help="verify SSH variables exist in .env (names only)")
    sub.add_parser("discover", help="read-only SSH discovery of restart mechanism and server state")
    apply_p = sub.add_parser("apply", help="confirmed rotation with backup and restore")
    apply_p.add_argument("--dry-run", action="store_true", help="print the plan only")
    apply_p.add_argument("--yes", action="store_true",
                         help="skip the typed confirmation (explicit use only)")
    return parser


COMMANDS: Dict[str, Callable[[argparse.Namespace], int]] = {
    "generate": cmd_generate,
    "check-env": cmd_check_env,
    "discover": cmd_discover,
    "apply": cmd_apply,
}


def main(argv: Optional[List[str]] = None) -> int:
    args = build_parser().parse_args(argv)
    try:
        return COMMANDS[args.command](args)
    except NotImplementedError as exc:
        print(f"Not implemented yet: {exc}", file=sys.stderr)
        return 2
    except RotationError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    except Exception as exc:  # never include exception details: they may carry secrets
        print(f"Unexpected error ({type(exc).__name__}).", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
