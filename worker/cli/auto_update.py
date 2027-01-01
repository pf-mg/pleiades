"""Auto-update of the Worker_Agent (spec worker-model-push-and-panel, Requirement 11).

The agent reads the Bundle_Manifest on the worker port, over the same verified TLS connection it already uses
(the Trust_Bundle), and decides everything by itself. The Gateway only serves the manifest, sends the ``policy``
flag that turns the fleet Auto_Update off, and records the ``agent_update_status`` messages.

One update, in order:

1. ``check_once``: the manifest names a version newer than ``VERSION`` and that version was not tried before
   (``update_attempted_version`` in the settings file). Every ``interval`` seconds (default one hour) and when the
   agent connects. A failed check or download does not count as an attempt: it is retried with a growing delay.
2. Download the bundle of this platform into ``<root>/update``, check its size and SHA-256 against the manifest,
   extract it into the sibling folder ``app.staged`` (no entry may leave the folder), check the layout and, on
   Windows, the Authenticode signature of the interpreters (the python.org build, signer "Python Software
   Foundation"). Any failed check deletes everything, reports ``failed`` and ends the attempt for that version.
3. Wait until no Active_Push, no allocation download and no measurement runs, stop taking jobs (drain), wait for
   the running jobs to end.
4. Write ``update-pending.json``, report ``updating``, start the swap helper (``swap/pleiades-worker-swap.ps1``)
   without a window and stop. The helper renames ``app`` to ``app.rollback`` and ``app.staged`` to ``app``,
   starts the scheduled task and waits for ``update-ok.json``. The new build writes that file once the Gateway
   accepted it (the first ``policy``). Without it, the helper puts the previous build back and writes
   ``update-result.json``, which the restored agent reports as ``rolled_back``.

The user is never asked anything and no window opens. On Linux the updater works for the ``install.sh --mode user``
install: the account owns the app folder and the ``systemd --user`` unit, the bundle is a ``tar.gz`` checked the same
way (size, SHA-256, layout) and the helper is ``swap/pleiades-worker-swap.sh``. The system install is owned by root
and the service user can neither rename it nor restart the unit, so the updater does nothing there (see
``docs/operations.md``).

Everything the updater touches from outside (HTTP, the clock, the swap, the signature check, the agent's busy
state) is passed in, so the tests run it in temporary folders with stub executables.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import os
import platform as _platform
import re
import shutil
import subprocess
import sys
import tarfile
import time
import zipfile
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any, Awaitable, Callable, Mapping, Optional

import httpx

from . import state
from .procflags import NO_WINDOW

logger = logging.getLogger("pleiades.worker.update")

MANIFEST_PATH = "/worker-bundles/manifest.json"
BUNDLE_PREFIX = "/worker-bundles/"
TASK_NAME = "pleiades-worker"

DEFAULT_CHECK_SECONDS = 3600
MIN_CHECK_SECONDS, MAX_CHECK_SECONDS = 60, 7 * 86400
DEFAULT_BOUND_SECONDS = 300
MIN_BOUND_SECONDS, MAX_BOUND_SECONDS = 60, 3600
BACKOFF_BASE_SECONDS = 60
BACKOFF_CAP_SECONDS = 6 * 3600
BUSY_POLL_SECONDS = 5.0
DRAIN_POLL_SECONDS = 1.0
DRAIN_MAX_SECONDS = 1800.0
MAX_BUNDLE_BYTES = 2 * 1024**3
MAX_MANIFEST_BYTES = 256 * 1024
MAX_ENTRIES = 100_000
MAX_UNPACKED_BYTES = 6 * 1024**3
DISK_FACTOR = 4  # the archive, its unpacked copy and room for the previous build

PENDING_FILE = "update-pending.json"
OK_FILE = "update-ok.json"
RESULT_FILE = "update-result.json"
SETTING_ATTEMPTED = "update_attempted_version"

SIGNER_PREFIX = "CN=Python Software Foundation,"
HELPER_NAME = "pleiades-worker-swap.ps1"

# Codes the Gateway shows next to a failed attempt.
CHECKSUM_MISMATCH = "checksum_mismatch"
INVALID_BUNDLE = "invalid_bundle"
SIGNATURE_INVALID = "signature_invalid"
DISK_SPACE = "insufficient_disk"
SWAP_NOT_STARTED = "swap_not_started"

_VERSION = re.compile(r"[0-9]{1,9}(?:\.[0-9]{1,9}){0,3}")
_FILE_NAME = re.compile(r"[A-Za-z0-9._-]{1,200}")
_SHA256 = re.compile(r"[0-9a-f]{64}")


# --- pure functions ---------------------------------------------------------------------------------


def parse_version(raw: object) -> Optional[tuple[int, ...]]:
    """Numeric components without trailing zeros, or ``None``. Same rule as ``server.workers.agent_update``."""
    if not isinstance(raw, str):
        return None
    text = raw.strip()
    if not _VERSION.fullmatch(text):
        return None
    parts = [int(p) for p in text.split(".")]
    while len(parts) > 1 and parts[-1] == 0:
        parts.pop()
    return tuple(parts)


def version_newer(candidate: object, current: object) -> bool:
    """True when ``candidate`` is higher than ``current``; an unparseable value on either side gives False."""
    new, old = parse_version(candidate), parse_version(current)
    return new is not None and old is not None and new > old


def update_allowed(current: str, manifest_version: object, enabled: bool, last_attempted: object = None) -> bool:
    """Try an update now: enabled, the manifest is newer, and that version was not attempted (Requirements 11.7, 11.8)."""
    if not enabled or not version_newer(manifest_version, current):
        return False
    if parse_version(last_attempted) is not None:
        return version_newer(manifest_version, last_attempted)
    return True


def backoff_seconds(failures: int) -> int:
    """Delay after ``failures`` failed checks or downloads in a row: 60 s, doubling, at most six hours."""
    if failures <= 0:
        return 0
    return min(BACKOFF_CAP_SECONDS, BACKOFF_BASE_SECONDS * 2 ** min(failures - 1, 20))


def clamp_seconds(value: object, default: int, low: int, high: int) -> int:
    if isinstance(value, bool) or not isinstance(value, int):
        return default
    return value if low <= value <= high else default


def platform_tag(platform: Optional[str] = None, machine: Optional[str] = None) -> Optional[str]:
    """``windows-x64`` or ``linux-x64`` (the suffix of the bundle file), ``None`` for any other platform."""
    platform = sys.platform if platform is None else platform
    machine = (machine if machine is not None else _platform.machine()).lower()
    if machine not in ("amd64", "x86_64", "x64"):
        return None
    if platform.startswith("win"):
        return "windows-x64"
    if platform.startswith("linux"):
        return "linux-x64"
    return None


@dataclass(frozen=True)
class BundleEntry:
    file: str
    sha256: str
    size: int


def manifest_version(manifest: object) -> Optional[str]:
    version = manifest.get("version") if isinstance(manifest, dict) else None
    return version if isinstance(version, str) and parse_version(version) is not None else None


def select_bundle(manifest: object, tag: str) -> Optional[BundleEntry]:
    """The manifest entry for this platform, or ``None`` when it is missing or malformed.

    The file name is plain (no path), ends with ``-<tag>.zip`` or ``-<tag>.tar.gz``, the SHA-256 is 64 hex digits and
    the size is a positive integer below ``MAX_BUNDLE_BYTES``.
    """
    entries = manifest.get("bundles") if isinstance(manifest, dict) else None
    if not isinstance(entries, list):
        return None
    for item in entries:
        if not isinstance(item, dict):
            continue
        name, digest, size = item.get("file"), item.get("sha256"), item.get("size")
        if not isinstance(name, str) or not _FILE_NAME.fullmatch(name) or name in (".", ".."):
            continue
        if not (name.endswith(f"-{tag}.zip") or name.endswith(f"-{tag}.tar.gz")):
            continue
        if not isinstance(digest, str) or not _SHA256.fullmatch(digest.lower()):
            continue
        if isinstance(size, bool) or not isinstance(size, int) or not 0 < size <= MAX_BUNDLE_BYTES:
            continue
        return BundleEntry(name, digest.lower(), size)
    return None


def safe_member(name: str) -> bool:
    """An archive entry name that stays inside the destination: relative, no ``..``, no drive, no backslash tricks."""
    if not name or "\x00" in name or "\\" in name or name.startswith("/") or re.match(r"^[A-Za-z]:", name):
        return False
    return ".." not in PurePosixPath(name).parts


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for block in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def verify_download(path: Path, entry: BundleEntry) -> bool:
    """True only when the file has the size and the SHA-256 of the manifest entry."""
    try:
        return path.stat().st_size == entry.size and file_sha256(path) == entry.sha256
    except OSError:
        return False


class BundleError(Exception):
    """The archive is not a valid Worker_Bundle (``code`` goes to the Gateway)."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def extract_bundle(archive: Path, destination: Path) -> None:
    """Unpack ``archive`` (zip or tar.gz) into ``destination``. Raises ``BundleError`` on an unsafe or oversized archive."""
    destination.mkdir(parents=True, exist_ok=True)
    if archive.name.endswith(".zip"):
        _extract_zip(archive, destination)
    elif archive.name.endswith(".tar.gz"):
        _extract_tar(archive, destination)
    else:
        raise BundleError(INVALID_BUNDLE)


def _extract_zip(archive: Path, destination: Path) -> None:
    try:
        with zipfile.ZipFile(archive) as bundle:
            infos = bundle.infolist()
            if len(infos) > MAX_ENTRIES or sum(i.file_size for i in infos) > MAX_UNPACKED_BYTES:
                raise BundleError(INVALID_BUNDLE)
            for info in infos:
                name = info.filename
                if not safe_member(name.rstrip("/")) and name.rstrip("/"):
                    raise BundleError(INVALID_BUNDLE)
                if (info.external_attr >> 16) & 0o170000 == 0o120000:  # a symbolic link
                    raise BundleError(INVALID_BUNDLE)
            root = destination.resolve()
            for info in infos:
                target = (destination / info.filename).resolve()
                if target != root and root not in target.parents:
                    raise BundleError(INVALID_BUNDLE)
            bundle.extractall(destination)
    except (zipfile.BadZipFile, OSError, RuntimeError) as exc:
        raise BundleError(INVALID_BUNDLE) from exc


def _extract_tar(archive: Path, destination: Path) -> None:
    data_filter = getattr(tarfile, "data_filter", None)
    if data_filter is None:
        raise BundleError(INVALID_BUNDLE)
    try:
        with tarfile.open(archive, "r:gz") as bundle:
            members = bundle.getmembers()
            if len(members) > MAX_ENTRIES or sum(m.size for m in members) > MAX_UNPACKED_BYTES:
                raise BundleError(INVALID_BUNDLE)
            if not all(safe_member(m.name.rstrip("/")) or not m.name.rstrip("/") for m in members):
                raise BundleError(INVALID_BUNDLE)
            bundle.extractall(destination, filter=data_filter)
    except (tarfile.TarError, OSError) as exc:
        raise BundleError(INVALID_BUNDLE) from exc


def required_files(tag: str) -> tuple[str, ...]:
    """Files a bundle of this platform must contain."""
    if tag == "windows-x64":
        return ("python/pleiades-worker.exe", "python/pleiades-workerw.exe", "python/python313.dll")
    return ("python/bin/python3",)


def verify_layout(staged: Path, tag: str) -> bool:
    return all((staged / name).is_file() for name in required_files(tag))


def windows_signature_error(staged: Path) -> Optional[str]:
    """Check the Authenticode signature of the interpreters of a staged Windows bundle.

    Status ``Valid`` and a signer subject that starts with ``SIGNER_PREFIX``, the python.org build the bundle keeps
    unchanged (the same kind of check the installer makes on the Ollama installer). Returns ``None`` when both
    files pass, else ``signature_invalid``. The path travels in the environment, never in the command text.
    """
    script = (
        "$s = Get-AuthenticodeSignature -LiteralPath $env:PLEIADES_SIGNED_FILE; "
        "$subject = if ($s.SignerCertificate) { $s.SignerCertificate.Subject } else { '' }; "
        "Write-Output ('{0}|{1}' -f $s.Status, $subject)"
    )
    shell = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    for name in ("python/pleiades-worker.exe", "python/pleiades-workerw.exe"):
        env = {**os.environ, "PLEIADES_SIGNED_FILE": str(staged / name)}
        try:
            out = subprocess.run(
                [str(shell), "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", script],
                capture_output=True, text=True, timeout=120, check=False, env=env, stdin=subprocess.DEVNULL,
                creationflags=NO_WINDOW,
            ).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            return SIGNATURE_INVALID
        status, _, subject = out.partition("|")
        if status != "Valid" or not subject.startswith(SIGNER_PREFIX):
            return SIGNATURE_INVALID
    return None


# --- folders ----------------------------------------------------------------------------------------


@dataclass(frozen=True)
class Layout:
    """The folders of one install. ``app`` is the running one; the others are its siblings."""

    app: Path
    root: Path
    staged: Path
    rollback: Path
    failed: Path
    downloads: Path

    @classmethod
    def for_app(cls, app: Path) -> "Layout":
        root = app.parent
        return cls(app, root, root / f"{app.name}.staged", root / f"{app.name}.rollback", root / f"{app.name}.failed", root / "update")


def _on_linux() -> bool:
    return sys.platform.startswith("linux")


def detect_layout() -> Optional[Layout]:
    """The install this process runs from: ``<app>/python/pleiades-workerw.exe`` (Windows bundle). ``None`` elsewhere.

    On Linux the bundle layout is ``<app>/python/bin/python3`` (``install.sh --mode user`` puts ``<app>`` under
    ``~/.local/share/pleiades-worker``). It counts only when the account can rename ``<app>`` and write beside it:
    the system install belongs to root, so there the answer is ``None`` and the agent does not update itself.

    ``PLEIADES_WORKER_APP_DIR`` names the folder explicitly (tests).
    """
    override = os.environ.get("PLEIADES_WORKER_APP_DIR")
    if override:
        return Layout.for_app(Path(override))
    exe = Path(sys.executable)
    if exe.parent.name == "python" and exe.name.lower() in ("pleiades-worker.exe", "pleiades-workerw.exe"):
        return Layout.for_app(exe.parent.parent)
    if _on_linux() and exe.parent.name == "bin" and exe.parent.parent.name == "python":
        app = exe.parent.parent.parent
        if os.access(app, os.W_OK | os.X_OK) and os.access(app.parent, os.W_OK | os.X_OK):
            return Layout.for_app(app)
    return None


def remove_tree(path: Path) -> None:
    if path.exists() or path.is_symlink():
        shutil.rmtree(path, ignore_errors=True)


# --- the swap ---------------------------------------------------------------------------------------


@dataclass(frozen=True)
class SwapPlan:
    layout: Layout
    target: str
    bound_seconds: int
    wait_pid: int
    state_dir: Path


def launch_windows_swap(plan: SwapPlan) -> None:
    """Start the swap helper without a window and without waiting for it. Raises ``OSError`` when it cannot start."""
    source = Path(__file__).parent / "swap" / HELPER_NAME
    helper_dir = plan.layout.downloads
    helper_dir.mkdir(parents=True, exist_ok=True)
    script = helper_dir / HELPER_NAME  # outside the app folder, which the helper renames
    shutil.copyfile(source, script)
    shell = Path(os.environ.get("SystemRoot", r"C:\Windows")) / "System32" / "WindowsPowerShell" / "v1.0" / "powershell.exe"
    layout = plan.layout
    command = [
        str(shell), "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(script),
        "-WaitPid", str(plan.wait_pid), "-AppDir", str(layout.app), "-StagedDir", str(layout.staged),
        "-RollbackDir", str(layout.rollback), "-FailedDir", str(layout.failed), "-StateDir", str(plan.state_dir),
        "-Target", plan.target, "-BoundSeconds", str(plan.bound_seconds), "-TaskName", TASK_NAME,
    ]  # fmt: skip
    # No window; its own process group so the helper outlives the agent (verified with a scheduled task).
    flags = NO_WINDOW | getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
    subprocess.Popen(  # noqa: S603 - fixed program, arguments are separate values
        command, cwd=str(layout.root), creationflags=flags, close_fds=True,
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )  # fmt: skip


LINUX_UNIT = "pleiades-worker.service"
LINUX_HELPER_NAME = "pleiades-worker-swap.sh"
INSTALL_MODE_ENV = "PLEIADES_WORKER_INSTALL_MODE"  # set to ``user`` by the ``systemd --user`` unit of install.sh


def linux_swap_command(plan: SwapPlan, script: Path) -> list[str]:
    """Arguments of ``pleiades-worker-swap.sh`` for a ``systemd --user`` install (one value per argument)."""
    layout = plan.layout
    return [
        "bash", str(script), "--wait-pid", str(plan.wait_pid), "--app", str(layout.app), "--staged", str(layout.staged),
        "--rollback", str(layout.rollback), "--failed", str(layout.failed), "--state", str(plan.state_dir),
        "--target", plan.target, "--bound", str(plan.bound_seconds), "--unit", LINUX_UNIT, "--user-manager",
    ]  # fmt: skip


def launch_linux_swap(plan: SwapPlan) -> None:
    """Start the Linux swap helper so that it outlives the agent. Raises ``OSError`` when it cannot start.

    The agent runs in the cgroup of its unit and systemd kills what is left there when the agent exits, so the helper
    starts as its own transient user unit (``systemd-run --user``). Without ``systemd-run`` it falls back to a new
    session, which only survives where the unit does not kill its cgroup.
    """
    source = Path(__file__).parent / "swap" / LINUX_HELPER_NAME
    helper_dir = plan.layout.downloads
    helper_dir.mkdir(parents=True, exist_ok=True)
    script = helper_dir / LINUX_HELPER_NAME  # outside the app folder, which the helper renames
    shutil.copyfile(source, script)
    script.chmod(0o700)
    command = linux_swap_command(plan, script)
    runner = shutil.which("systemd-run")
    if runner:
        unit = f"pleiades-worker-swap-{plan.wait_pid}"
        try:
            subprocess.run(  # noqa: S603 - fixed program, arguments are separate values
                [runner, "--user", "--quiet", "--collect", "--unit", unit, *command],
                cwd=str(plan.layout.root), check=True, timeout=30, stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            )  # fmt: skip
            return
        except (subprocess.SubprocessError, OSError) as exc:
            raise OSError("systemd-run could not start the swap helper") from exc
    subprocess.Popen(  # noqa: S603
        command, cwd=str(plan.layout.root), start_new_session=True, close_fds=True,
        stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
    )  # fmt: skip


# --- network ----------------------------------------------------------------------------------------


class FetchError(Exception):
    """The manifest or the bundle could not be read (network, status, size). It is retried with a growing delay."""


class HttpFetcher:
    """Reads the manifest and the bundle from the worker port. Only that server is contacted, with the Trust_Bundle."""

    def __init__(self, server_url: str, *, timeout: float = 30.0) -> None:
        self._base = server_url.rstrip("/")
        self._timeout = timeout

    def _client(self) -> httpx.Client:
        from .proxy import server_proxy_url  # noqa: PLC0415
        from .tls import context_for  # noqa: PLC0415

        return httpx.Client(
            timeout=self._timeout, trust_env=False, proxy=server_proxy_url(self._base),
            verify=context_for(self._base) or True, follow_redirects=False,
        )  # fmt: skip

    def get_manifest(self) -> dict[str, Any]:
        try:
            with self._client() as client:
                response = client.get(self._base + MANIFEST_PATH)
            if response.status_code != 200 or len(response.content) > MAX_MANIFEST_BYTES:
                raise FetchError(f"manifest status {response.status_code}")
            data = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise FetchError(type(exc).__name__) from None
        if not isinstance(data, dict):
            raise FetchError("manifest is not an object")
        return data

    def download(self, file: str, destination: Path, expected_size: int) -> None:
        """Stream ``file`` to ``destination``, never more than ``expected_size`` bytes."""
        if not _FILE_NAME.fullmatch(file):
            raise FetchError("bad file name")
        try:
            with self._client() as client, client.stream("GET", self._base + BUNDLE_PREFIX + file) as response:
                if response.status_code != 200:
                    raise FetchError(f"bundle status {response.status_code}")
                received = 0
                with destination.open("wb") as out:
                    for block in response.iter_bytes(1024 * 1024):
                        received += len(block)
                        if received > expected_size:
                            raise FetchError("bundle larger than the manifest says")
                        out.write(block)
        except (httpx.HTTPError, OSError) as exc:
            raise FetchError(type(exc).__name__) from None


# --- the updater ------------------------------------------------------------------------------------


def _read_marker(directory: Path, name: str) -> Optional[dict[str, Any]]:
    try:
        data = json.loads((directory / name).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _write_marker(directory: Path, name: str, body: Mapping[str, Any]) -> None:
    directory.mkdir(parents=True, exist_ok=True)
    tmp = directory / (name + ".tmp")
    tmp.write_text(json.dumps(dict(body)), encoding="utf-8")
    os.replace(tmp, directory / name)


@dataclass
class Staged:
    version: str
    entry: BundleEntry


class AutoUpdater:
    """The agent's update logic. One object for the life of the process; ``run(ws)`` runs once per connection.

    ``send(ws, message)`` writes to the Gateway. ``blocked()`` is true while an Active_Push, an allocation
    download or a measurement runs (the update waits). ``running_jobs()`` counts the jobs in progress.
    ``set_draining(bool)`` stops or resumes taking jobs. ``request_stop()`` ends the agent after the swap started.
    """

    def __init__(
        self,
        *,
        version: str,
        send: Callable[[Any, dict[str, Any]], Awaitable[None]],
        blocked: Callable[[], bool],
        running_jobs: Callable[[], int],
        set_draining: Callable[[bool], None],
        request_stop: Callable[[], None],
        fetcher: Any,
        layout: Optional[Layout],
        tag: Optional[str],
        launch_swap: Callable[[SwapPlan], None] = launch_windows_swap,
        verify_signature: Callable[[Path], Optional[str]] = lambda staged: None,
        free_bytes: Callable[[Path], int] = lambda path: shutil.disk_usage(path).free,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        pid: int = 0,
    ) -> None:
        self.version = version
        self._send, self._blocked, self._running_jobs = send, blocked, running_jobs
        self._set_draining, self._request_stop = set_draining, request_stop
        self._fetcher, self._layout, self._tag = fetcher, layout, tag
        self._launch_swap, self._verify_signature, self._free = launch_swap, verify_signature, free_bytes
        self._sleep = sleep
        self._pid = pid or os.getpid()
        self.enabled = False  # until the first ``policy`` says so
        self.interval = DEFAULT_CHECK_SECONDS
        self.bound = DEFAULT_BOUND_SECONDS
        self.failures = 0
        self.staged: Optional[Staged] = None
        self.draining = False
        self._policy_seen = asyncio.Event()
        self._startup_report: Optional[dict[str, Any]] = None
        self._confirm_target: Optional[str] = None
        self._unsupported_logged = False
        self._committed = False  # the swap helper started: the agent is ending, do not reopen the slots

    # -- start-up and policy --------------------------------------------------------------
    def startup(self) -> None:
        """Read the markers a previous update left, and delete what a crash left behind. Call once before connecting."""
        directory = state.state_dir()
        pending, result = _read_marker(directory, PENDING_FILE), _read_marker(directory, RESULT_FILE)
        if pending is not None and pending.get("target") == self.version:
            self._confirm_target = self.version  # the new build: confirm once the Gateway accepted the connection
            self._startup_report = {"state": "current", "target_version": self.version, "result": "updated"}
        elif pending is not None or result is not None:
            target = str((pending or result or {}).get("target") or "")[:50] or None
            code = str((result or {}).get("code") or "no_reconnect")[:100]
            outcome = "failed" if (result or {}).get("state") == "failed" else "rolled_back"
            self._startup_report = {"state": outcome, "target_version": target, "code": code}
            for name in (PENDING_FILE, RESULT_FILE):
                (directory / name).unlink(missing_ok=True)
        if self._layout is not None and pending is None:
            for folder in (self._layout.staged, self._layout.failed, self._layout.downloads):
                remove_tree(folder)

    def new_session(self) -> None:
        """A new connection: the next check waits for its ``policy`` and then runs at once."""
        self._policy_seen.clear()

    async def on_policy(self, ws: Any, message: Mapping[str, Any]) -> None:
        """Take the settings of a ``policy`` message, confirm a new build, report what the last update did."""
        self.enabled = message.get("auto_update_enabled") is not False
        self.interval = clamp_seconds(message.get("update_check_seconds"), DEFAULT_CHECK_SECONDS, MIN_CHECK_SECONDS, MAX_CHECK_SECONDS)
        self.bound = clamp_seconds(message.get("update_bound_seconds"), DEFAULT_BOUND_SECONDS, MIN_BOUND_SECONDS, MAX_BOUND_SECONDS)
        directory = state.state_dir()
        if self._confirm_target is not None:
            _write_marker(directory, OK_FILE, {"target": self._confirm_target, "at": time.time()})
            (directory / PENDING_FILE).unlink(missing_ok=True)
            self._confirm_target = None
        if self._startup_report is not None:
            report, self._startup_report = self._startup_report, None
            await self._send(ws, {"type": "agent_update_status", **report})
            (directory / RESULT_FILE).unlink(missing_ok=True)
        self._policy_seen.set()

    # -- one connection -------------------------------------------------------------------
    async def run(self, ws: Any) -> None:
        """Check when connected and then every ``interval`` seconds (longer after a failure), until cancelled."""
        await self._policy_seen.wait()
        while True:
            try:
                delay = await self.check_once(ws)
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001 - an update bug must never stop the worker
                logger.exception("update check failed")
                self.failures += 1
                delay = backoff_seconds(self.failures)
            await self._sleep(max(1.0, float(delay)))

    async def check_once(self, ws: Any) -> float:
        """One pass: look at the manifest and, when it names a newer untried version, stage and install it."""
        layout, tag = self._layout, self._tag
        if layout is None or tag is None:
            if not self._unsupported_logged:
                logger.info("auto-update is not available for this install; the agent stays as it is")
                self._unsupported_logged = True
            return float(self.interval)
        if not self.enabled:
            self.discard_staged()
            self.failures = 0
            return float(self.interval)
        try:
            manifest = await asyncio.to_thread(self._fetcher.get_manifest)
        except FetchError as exc:
            return self._failed_fetch("manifest", exc)
        latest = manifest_version(manifest)
        entry = select_bundle(manifest, tag)
        if latest is None or entry is None:
            return self._failed_fetch("manifest", FetchError("no bundle for this platform"))
        attempted = state.load_config().get(SETTING_ATTEMPTED)
        if not update_allowed(self.version, latest, self.enabled, attempted):
            self.failures = 0
            if not version_newer(latest, self.version):
                self.discard_staged()
            return float(self.interval)
        if self.staged is None or self.staged.version != latest:
            self.discard_staged()
            outcome = await self._stage(ws, latest, entry)
            if outcome is not None:
                return outcome
        self.failures = 0  # the manifest and the download both worked
        installed = await self._install_when_idle(ws)
        return float(self.interval) if installed is None else installed

    def _failed_fetch(self, what: str, exc: Exception) -> float:
        self.failures += 1
        delay = backoff_seconds(self.failures)
        logger.warning("update %s unavailable (%s); next try in %d s", what, exc, delay)
        return float(delay)

    # -- staging --------------------------------------------------------------------------
    def discard_staged(self) -> None:
        self.staged = None
        if self._layout is not None:
            for folder in (self._layout.staged, self._layout.downloads):
                remove_tree(folder)

    async def _stage(self, ws: Any, latest: str, entry: BundleEntry) -> Optional[float]:
        """Download, verify and extract. Returns ``None`` on success, else the seconds to wait before the next pass."""
        layout, tag = self._layout, self._tag
        assert layout is not None and tag is not None
        try:
            layout.root.mkdir(parents=True, exist_ok=True)
            if self._free(layout.root) < entry.size * DISK_FACTOR:
                return await self._fail(ws, latest, DISK_SPACE)
            layout.downloads.mkdir(parents=True, exist_ok=True)
            archive = layout.downloads / entry.file
            try:
                await asyncio.to_thread(self._fetcher.download, entry.file, archive, entry.size)
            except FetchError as exc:
                remove_tree(layout.downloads)
                return self._failed_fetch("download", exc)
            if not verify_download(archive, entry):
                logger.warning("the downloaded bundle does not match the manifest; it was deleted")
                return await self._fail(ws, latest, CHECKSUM_MISMATCH)
            try:
                await asyncio.to_thread(extract_bundle, archive, layout.staged)
            except BundleError as exc:
                return await self._fail(ws, latest, exc.code)
            if not verify_layout(layout.staged, tag):
                return await self._fail(ws, latest, INVALID_BUNDLE)
            error = await asyncio.to_thread(self._verify_signature, layout.staged)
            if error is not None:
                return await self._fail(ws, latest, error)
        except OSError as exc:
            logger.warning("the update could not be staged (%s)", type(exc).__name__)
            return await self._fail(ws, latest, INVALID_BUNDLE)
        remove_tree(layout.downloads)  # the archive is not needed once it is unpacked
        self.staged = Staged(latest, entry)
        logger.info("update %s downloaded and verified; waiting for an idle worker", latest)
        return None

    async def _fail(self, ws: Any, version: str, code: str) -> float:
        """End the attempt for ``version``: delete the files, never try it again, tell the Gateway."""
        logger.warning("update to %s failed: %s", version, code)
        self.discard_staged()
        state.update_config(**{SETTING_ATTEMPTED: version})
        await self._send(ws, {"type": "agent_update_status", "state": "failed", "target_version": version, "code": code})
        return float(self.interval)

    # -- installing -----------------------------------------------------------------------
    async def _install_when_idle(self, ws: Any) -> Optional[float]:
        """Wait for no push, allocation or measurement, drain the jobs, then start the swap. ``None``: nothing to wait for."""
        staged, layout = self.staged, self._layout
        assert staged is not None and layout is not None
        while self._blocked():
            if not self.enabled:
                self.discard_staged()
                return float(self.interval)
            await self._sleep(BUSY_POLL_SECONDS)
        self.draining = True
        self._set_draining(True)
        try:
            waited = 0.0
            while self._running_jobs() > 0:
                if waited >= DRAIN_MAX_SECONDS or not self.enabled:
                    self._resume()
                    return float(self.interval)  # the jobs did not end in time: keep the staged update, try later
                await self._sleep(DRAIN_POLL_SECONDS)
                waited += DRAIN_POLL_SECONDS
            if self._blocked() or not self.enabled:
                self._resume()
                return float(BUSY_POLL_SECONDS)
            return await self._swap(ws, staged, layout)
        except BaseException:
            if not self._committed:
                self._resume()
            raise

    def _resume(self) -> None:
        self.draining = False
        self._set_draining(False)

    async def _swap(self, ws: Any, staged: Staged, layout: Layout) -> Optional[float]:
        directory = state.state_dir()
        state.update_config(**{SETTING_ATTEMPTED: staged.version})  # one attempt per version, whatever happens next
        _write_marker(
            directory, PENDING_FILE,
            {"target": staged.version, "previous": self.version, "bound_seconds": self.bound, "at": time.time()},
        )  # fmt: skip
        plan = SwapPlan(layout, staged.version, self.bound, self._pid, directory)
        try:
            self._launch_swap(plan)
        except OSError as exc:
            logger.warning("the swap helper could not start (%s)", type(exc).__name__)
            (directory / PENDING_FILE).unlink(missing_ok=True)
            self._resume()
            return await self._fail(ws, staged.version, SWAP_NOT_STARTED)
        self._committed = True
        await self._send(ws, {"type": "agent_update_status", "state": "updating", "target_version": staged.version})
        logger.info("installing %s: the agent stops now and the helper swaps the folders", staged.version)
        self._request_stop()
        await self._sleep(3600)  # the agent ends; this task is cancelled with the connection
        return None


def default_updater(
    *, version: str, server_url: str, send, blocked, running_jobs, set_draining, request_stop
) -> AutoUpdater:
    """The updater of a real agent.

    Windows: SHA-256 check, Authenticode check, the PowerShell helper. Linux: the same size, SHA-256 and layout checks
    (Authenticode has no Linux equivalent; the manifest travels over the verified TLS connection) and the shell
    helper, for the ``--mode user`` install only. A system install is owned by root, so ``detect_layout`` and the
    install mode keep the updater idle there.
    """
    layout, tag = detect_layout(), platform_tag()
    windows = layout is not None and tag == "windows-x64" and os.name == "nt"
    linux = (
        layout is not None and tag == "linux-x64" and _on_linux()
        and os.environ.get(INSTALL_MODE_ENV) == "user"
    )  # fmt: skip
    supported = windows or linux
    return AutoUpdater(
        version=version, send=send, blocked=blocked, running_jobs=running_jobs, set_draining=set_draining,
        request_stop=request_stop, fetcher=HttpFetcher(server_url), layout=layout if supported else None,
        tag=tag if supported else None,
        launch_swap=launch_linux_swap if linux else launch_windows_swap,
        verify_signature=(lambda staged: None) if linux else windows_signature_error,
    )  # fmt: skip
