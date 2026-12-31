"""Local state of the worker: settings file, token file and status file.

The token lives in its own file, readable only by the current user. The state never holds prompts or
answers. Files are written next to each other in one directory (``PLEIADES_WORKER_HOME`` overrides it).
"""
from __future__ import annotations

import contextlib
import getpass
import json
import os
import subprocess
import tempfile
import time
from pathlib import Path
from typing import Any, Iterator, Optional

from .pause import PauseRecord, parse_pause_record, serialize_pause_record
from .procflags import NO_WINDOW

CONFIG_FILE = "worker.json"
TOKEN_FILE = "worker.token"
NEXT_TOKEN_FILE = "worker.token.next"
STATUS_FILE = "status.json"
TOKEN_PREFIX = "pld_wk_"
STATUS_FRESH_SECONDS = 45
PAUSE_KEY = "pause"
BENCHMARK_LOCK = "benchmark.lock"
BENCHMARK_LOCK_MAX_SECONDS = 3600


def state_dir() -> Path:
    override = os.environ.get("PLEIADES_WORKER_HOME")
    if override:
        return Path(override)
    if os.name == "nt":
        return Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local") / "Pleiades" / "worker" / "gateway"
    return Path.home() / ".pleiades" / "worker"


def _restrict(path: Path) -> None:
    """Leave only the current user with access to ``path``."""
    if os.name != "nt":
        path.chmod(0o600 if path.is_file() else 0o700)
        return
    user = os.environ.get("USERNAME") or getpass.getuser()
    result = subprocess.run(
        ["icacls", str(path), "/inheritance:r", "/grant:r", f"{user}:(F)" if path.is_file() else f"{user}:(OI)(CI)F"],
        capture_output=True,
        check=False,
        stdin=subprocess.DEVNULL,
        creationflags=NO_WINDOW,
    )
    if result.returncode != 0:
        raise OSError("could not restrict access to the state directory")


def _atomic_write(path: Path, data: str, *, private: bool) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(dir=path.parent, prefix=path.name + ".")
    tmp = Path(tmp_name)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(data)
        if private:
            _restrict(tmp)
        os.replace(tmp, path)
    except BaseException:
        tmp.unlink(missing_ok=True)
        raise


def ensure_state_dir() -> Path:
    directory = state_dir()
    directory.mkdir(parents=True, exist_ok=True)
    _restrict(directory)
    return directory


def read_json(name: str) -> dict[str, Any]:
    path = state_dir() / name
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    return data if isinstance(data, dict) else {}


def load_config() -> dict[str, Any]:
    return read_json(CONFIG_FILE)


def save_config(config: dict[str, Any]) -> None:
    ensure_state_dir()
    _atomic_write(state_dir() / CONFIG_FILE, json.dumps(config, indent=2), private=True)


def update_config(**changes: Any) -> dict[str, Any]:
    config = load_config()
    config.update(changes)
    save_config(config)
    return config


def load_pause() -> Optional[PauseRecord]:
    """The stored pause record, or ``None`` when there is none or it is not a whole valid one."""
    return parse_pause_record(load_config().get(PAUSE_KEY))


def store_pause(record: PauseRecord) -> None:
    update_config(**{PAUSE_KEY: serialize_pause_record(record)})


def clear_pause() -> None:
    config = load_config()
    if PAUSE_KEY in config:
        del config[PAUSE_KEY]
        save_config(config)


def discard_invalid_pause() -> bool:
    """Drop a pause record that has no valid deadline, and the unlimited ``paused`` flag of an earlier build.

    Nothing is converted and nothing is sent to the Gateway: the worker then follows the Gateway Pause_State.
    Returns True when the file was changed.
    """
    config = load_config()
    stale = "paused" in config or (PAUSE_KEY in config and parse_pause_record(config[PAUSE_KEY]) is None)
    if not stale:
        return False
    config.pop("paused", None)
    if parse_pause_record(config.get(PAUSE_KEY)) is None:
        config.pop(PAUSE_KEY, None)
    save_config(config)
    return True


def set_default_runtime(runtime: str) -> bool:
    """Save ``runtime`` only when the settings hold no ``runtime`` key. Any saved value, even ``auto``, is a choice and stays.

    Returns True when the file was changed.
    """
    config = load_config()
    if config.get("runtime"):
        return False
    config["runtime"] = runtime
    save_config(config)
    return True


def save_token(token: str) -> None:
    ensure_state_dir()
    _atomic_write(state_dir() / TOKEN_FILE, token, private=True)


def load_token() -> Optional[str]:
    try:
        token = (state_dir() / TOKEN_FILE).read_text(encoding="utf-8").strip()
    except OSError:
        return None
    return token if token.startswith(TOKEN_PREFIX) else None


def save_next_token(token: str) -> None:
    """Keep the token of a rotation next to the current one, with the same access rules. The next connection uses it."""
    ensure_state_dir()
    _atomic_write(state_dir() / NEXT_TOKEN_FILE, token, private=True)
def load_next_token() -> Optional[str]:
    try:
        token = (state_dir() / NEXT_TOKEN_FILE).read_text(encoding="utf-8").strip()
    except OSError:
        return None
    return token if token.startswith(TOKEN_PREFIX) else None
def clear_next_token() -> None:
    (state_dir() / NEXT_TOKEN_FILE).unlink(missing_ok=True)
def promote_next_token() -> Optional[str]:
    """The next token becomes the current one (the Gateway accepted it). Returns it, or ``None`` when there is none."""
    token = load_next_token()
    if token is None:
        return None
    save_token(token)
    clear_next_token()
    return token
def clear_registration() -> None:
    for name in (TOKEN_FILE, NEXT_TOKEN_FILE, CONFIG_FILE, STATUS_FILE):
        (state_dir() / name).unlink(missing_ok=True)


@contextlib.contextmanager
def benchmark_lock() -> Iterator[None]:
    """Marks a benchmark in progress, so a running agent accepts no job meanwhile."""
    path = state_dir() / BENCHMARK_LOCK
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(str(os.getpid()), encoding="utf-8")
    try:
        yield
    finally:
        path.unlink(missing_ok=True)


def benchmark_active() -> bool:
    """Whether a benchmark started by the CLI is running. A lock older than an hour is a crash leftover."""
    try:
        return time.time() - (state_dir() / BENCHMARK_LOCK).stat().st_mtime < BENCHMARK_LOCK_MAX_SECONDS
    except OSError:
        return False


def write_status(**fields: Any) -> None:
    fields["pid"] = os.getpid()
    fields["updated_at"] = time.time()
    try:
        _atomic_write(state_dir() / STATUS_FILE, json.dumps(fields), private=False)
    except OSError:
        pass  # the status file is informational; it must not stop the worker


def read_status() -> dict[str, Any]:
    """The status written by ``run``, or ``{}`` when it is missing or stale."""
    status = read_json(STATUS_FILE)
    if time.time() - float(status.get("updated_at") or 0) > STATUS_FRESH_SECONDS:
        return {}
    return status
