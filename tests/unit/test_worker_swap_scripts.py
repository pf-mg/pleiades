"""The folder-swap helpers of the Worker_Agent auto-update, run with stub executables in temporary folders
(spec worker-model-push-and-panel, Requirements 11.5, 11.6, 22.7).

``pleiades-worker-swap.ps1`` (Windows) and ``pleiades-worker-swap.sh`` (Linux) get a staged folder, rename it over
the app folder, start the worker and wait for the new build to write ``update-ok.json``. The "worker" here is a
stub (``stub.py``, started with the Python interpreter of the test): it records each start in ``runs.log`` and,
when it is the new build and ``connect`` is on, writes the confirmation the real agent writes after the Gateway
accepted it. The helpers get ``-StartExe`` (``--start-exe``), so no scheduled task or service is touched.
"""

from __future__ import annotations

import asyncio
import hashlib
import io
import json
import os
import shutil
import subprocess
import sys
import time
import zipfile
from pathlib import Path

import pytest

from cli import auto_update as au
from cli import state

REPO = Path(__file__).resolve().parents[2]
SWAP = REPO / "worker" / "cli" / "swap"
PS1 = SWAP / "pleiades-worker-swap.ps1"
SH = SWAP / "pleiades-worker-swap.sh"
TARGET = "1.2.0"

STUB = """\
import json, os, pathlib
here = pathlib.Path(__file__).parent
version = (here / "version.txt").read_text().strip()
state = pathlib.Path(os.environ["STUB_STATE"])
state.mkdir(parents=True, exist_ok=True)
with (state / "runs.log").open("a") as log:
    log.write(version + " started\\n")
if version == "new" and (here / "connect").exists():
    (state / "update-ok.json").write_text(json.dumps({"target": os.environ["STUB_TARGET"]}))
"""

windows_only = pytest.mark.skipif(os.name != "nt" or shutil.which("powershell") is None, reason="needs Windows PowerShell")
linux_only = pytest.mark.skipif(sys.platform != "linux" or shutil.which("bash") is None, reason="needs Linux and bash")


def dead_pid() -> int:
    process = subprocess.Popen([sys.executable, "-c", "pass"])
    process.wait()
    return process.pid


class Tree:
    """``worker/app`` (the old build), ``worker/app.staged`` (the new one) and a state folder, under ``tmp_path``."""

    def __init__(self, tmp_path: Path, *, connect: bool) -> None:
        self.root = tmp_path / "Pleiades" / "worker"
        self.app, self.staged = self.root / "app", self.root / "app.staged"
        self.rollback, self.failed = self.root / "app.rollback", self.root / "app.failed"
        self.state = tmp_path / "state"
        self.state.mkdir()
        for folder, version in ((self.app, "old"), (self.staged, "new")):
            folder.mkdir(parents=True)
            (folder / "version.txt").write_text(version)
            (folder / "stub.py").write_text(STUB)
        if connect:
            (self.staged / "connect").write_text("")
        self.env = {**os.environ, "STUB_STATE": str(self.state), "STUB_TARGET": TARGET}

    def runs(self) -> list[str]:
        path = self.state / "runs.log"
        return path.read_text().splitlines() if path.exists() else []

    def wait_runs(self, count: int, seconds: float = 20.0) -> list[str]:
        deadline = time.monotonic() + seconds
        while len(self.runs()) < count and time.monotonic() < deadline:
            time.sleep(0.2)
        return self.runs()

    def version(self, folder: Path) -> str | None:
        path = folder / "version.txt"
        return path.read_text() if path.exists() else None

    def result(self) -> dict | None:
        path = self.state / "update-result.json"
        return json.loads(path.read_text("utf-8-sig")) if path.exists() else None


def run_ps1(tree: Tree, *, wait_pid: int | None = None, bound: int = 60, wait: int = 120, timeout: int = 120):
    command = [
        shutil.which("powershell"), "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(PS1),
        "-WaitPid", str(dead_pid() if wait_pid is None else wait_pid), "-AppDir", str(tree.app), "-StagedDir", str(tree.staged),
        "-RollbackDir", str(tree.rollback), "-FailedDir", str(tree.failed), "-StateDir", str(tree.state), "-Target", TARGET,
        "-BoundSeconds", str(bound), "-WaitSeconds", str(wait), "-StartExe", sys.executable, "-StartArgs", str(tree.app / "stub.py"),
    ]  # fmt: skip
    return subprocess.run(command, env=tree.env, capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL)


# --- Windows helper ---------------------------------------------------------------------------


@windows_only
def test_a_staged_update_swaps_the_folders_and_keeps_the_previous_build_for_the_way_back(tmp_path):
    tree = Tree(tmp_path, connect=True)
    tree.rollback.mkdir()
    (tree.rollback / "version.txt").write_text("two builds ago")  # the rollback of an earlier update is replaced
    result = run_ps1(tree)
    assert result.returncode == 0, result.stdout + result.stderr
    assert tree.version(tree.app) == "new" and tree.version(tree.rollback) == "old"
    assert not tree.staged.exists() and not tree.failed.exists() and tree.result() is None
    assert tree.wait_runs(1) == ["new started"]
    assert json.loads((tree.state / "update-ok.json").read_text())["target"] == TARGET
    log = (tree.state / "logs" / "update.log").read_text()
    assert "swapped" in log and "complete" in log


@windows_only
def test_a_build_that_never_connects_is_rolled_back_and_the_old_one_runs_again(tmp_path):
    tree = Tree(tmp_path, connect=False)
    result = run_ps1(tree, bound=3)
    assert result.returncode == 2, result.stdout + result.stderr
    assert tree.version(tree.app) == "old"  # the previous build is back in place
    assert not tree.staged.exists() and not tree.rollback.exists() and not tree.failed.exists()
    assert tree.result() == {**tree.result(), "state": "rolled_back", "target": TARGET, "code": "no_reconnect"}
    assert not (tree.state / "update-ok.json").exists()
    assert tree.wait_runs(2) == ["new started", "old started"]  # the new build tried, then the old one was started
    assert "rolling back" in (tree.state / "logs" / "update.log").read_text()


@windows_only
def test_a_stale_confirmation_of_an_earlier_update_does_not_count(tmp_path):
    tree = Tree(tmp_path, connect=False)
    (tree.state / "update-ok.json").write_text(json.dumps({"target": TARGET}))  # left by an earlier try
    assert run_ps1(tree, bound=3).returncode == 2
    assert tree.version(tree.app) == "old"


@windows_only
def test_nothing_changes_when_the_agent_does_not_exit(tmp_path):
    tree = Tree(tmp_path, connect=True)
    sleeper = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"])
    try:
        result = run_ps1(tree, wait_pid=sleeper.pid, wait=2)
    finally:
        sleeper.kill()
        sleeper.wait()
    assert result.returncode == 1
    assert tree.version(tree.app) == "old" and not tree.staged.exists() and not tree.rollback.exists()
    assert tree.result()["code"] == "agent_did_not_exit" and tree.runs() == []


@windows_only
def test_a_folder_that_cannot_be_renamed_leaves_the_previous_build_running(tmp_path):
    tree = Tree(tmp_path, connect=True)
    # A process whose working directory is the app folder keeps Windows from renaming it.
    holder = subprocess.Popen([sys.executable, "-c", "import time; time.sleep(60)"], cwd=tree.app)
    try:
        result = run_ps1(tree, timeout=180)
    finally:
        holder.kill()
        holder.wait()
    assert result.returncode == 1, result.stdout + result.stderr
    assert tree.version(tree.app) == "old" and not tree.rollback.exists() and not tree.staged.exists()
    assert tree.result()["state"] == "failed" and tree.result()["code"] == "swap_failed"
    assert tree.wait_runs(1) == ["old started"]


def test_the_powershell_helper_is_ascii_and_has_no_prompt_or_window():
    text = PS1.read_text("utf-8")
    text.encode("ascii")
    for forbidden in ("Read-Host", "Out-GridView", "MessageBox", "-Verb RunAs", "Invoke-WebRequest", "Invoke-RestMethod"):
        assert forbidden not in text
    assert "-WindowStyle Hidden" in text and "Start-ScheduledTask" in text and "update-ok.json" in text


# --- the agent and the helper together --------------------------------------------------------


def bundle_zip(connect: bool) -> bytes:
    files = {
        "python/pleiades-worker.exe": b"MZ", "python/pleiades-workerw.exe": b"MZ", "python/python313.dll": b"dll",
        "version.txt": b"new", "stub.py": STUB.encode(),
    }  # fmt: skip
    if connect:
        files["connect"] = b""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as zf:
        for name, data in files.items():
            zf.writestr(name, data)
    return buf.getvalue()


class Fetcher:
    def __init__(self, data: bytes) -> None:
        self.data = data
        self.manifest = {
            "version": TARGET,
            "bundles": [{"file": f"pleiades-worker-{TARGET}-windows-x64.zip", "sha256": hashlib.sha256(data).hexdigest(), "size": len(data)}],
        }

    def get_manifest(self):
        return self.manifest

    def download(self, file, destination, expected_size):
        destination.write_bytes(self.data)


def make_updater(layout, version, sent, launch=None):
    async def send(ws, message):
        sent.append(message)

    async def no_sleep(seconds):
        await asyncio.sleep(0)

    return au.AutoUpdater(
        version=version, send=send, blocked=lambda: False, running_jobs=lambda: 0, set_draining=lambda d: None,
        request_stop=lambda: None, fetcher=Fetcher(bundle_zip(False)), layout=layout, tag="windows-x64",
        launch_swap=launch or (lambda plan: None), sleep=no_sleep, pid=dead_pid(),
    )  # fmt: skip


@windows_only
@pytest.mark.parametrize("new_build_connects", [True, False], ids=["new-build-connects", "new-build-never-connects"])
def test_the_agent_stages_the_bundle_and_the_helper_swaps_it_and_either_confirms_or_rolls_back(tmp_path, monkeypatch, new_build_connects):
    monkeypatch.setenv("PLEIADES_WORKER_HOME", str(tmp_path / "gateway"))
    tree = Tree(tmp_path, connect=False)
    shutil.rmtree(tree.staged)  # the agent stages it itself
    helpers: list[subprocess.Popen] = []

    def launch(plan: au.SwapPlan) -> None:
        # The real launch starts this script with the scheduled task; here it starts the stub instead.
        helpers.append(subprocess.Popen(
            [shutil.which("powershell"), "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File", str(PS1),
             "-WaitPid", str(plan.wait_pid), "-AppDir", str(plan.layout.app), "-StagedDir", str(plan.layout.staged),
             "-RollbackDir", str(plan.layout.rollback), "-FailedDir", str(plan.layout.failed), "-StateDir", str(plan.state_dir),
             "-Target", plan.target, "-BoundSeconds", "4", "-StartExe", sys.executable, "-StartArgs", str(plan.layout.app / "stub.py")],
            env={**tree.env, "STUB_STATE": str(tmp_path / "gateway")}, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        ))  # fmt: skip

    layout = au.Layout.for_app(tree.app)
    sent: list[dict] = []
    old = make_updater(layout, "1.1.0", sent, launch)
    asyncio.run(old.on_policy(None, {"type": "policy", "models": [], "update_bound_seconds": 60}))
    asyncio.run(old.check_once(None))
    assert [m["state"] for m in sent] == ["updating"] and len(helpers) == 1
    assert (tmp_path / "gateway" / au.PENDING_FILE).exists()

    deadline = time.monotonic() + 30
    while tree.version(tree.app) != "new" and time.monotonic() < deadline:
        time.sleep(0.2)
    assert tree.version(tree.app) == "new" and tree.version(tree.rollback) == "old"  # swapped, the old build is kept

    sent.clear()
    if new_build_connects:
        new = make_updater(layout, TARGET, sent)  # the new process: it starts, the Gateway accepts it
        new.startup()
        asyncio.run(new.on_policy(None, {"type": "policy", "models": []}))
        assert helpers[0].wait(timeout=60) == 0
        assert [(m["state"], m["target_version"]) for m in sent] == [("current", TARGET)]
        assert tree.version(tree.app) == "new" and not (tmp_path / "gateway" / au.PENDING_FILE).exists()
    else:
        assert helpers[0].wait(timeout=60) == 2  # no confirmation within the bound: the helper puts the old build back
        assert tree.version(tree.app) == "old" and not tree.rollback.exists() and not tree.failed.exists()
        restored = make_updater(layout, "1.1.0", sent)  # the restored process reports the rollback
        restored.startup()
        asyncio.run(restored.on_policy(None, {"type": "policy", "models": []}))
        assert [(m["state"], m["target_version"], m["code"]) for m in sent] == [("rolled_back", TARGET, "no_reconnect")]
        # And it will not try that version again.
        assert state.load_config()[au.SETTING_ATTEMPTED] == TARGET
        assert not au.update_allowed("1.1.0", TARGET, True, state.load_config()[au.SETTING_ATTEMPTED])


# --- Linux helper -----------------------------------------------------------------------------


@pytest.mark.skipif(shutil.which("bash") is None or sys.platform == "win32", reason="bash not available")
def test_the_shell_helper_has_valid_syntax_and_is_ascii_with_lf_endings():
    data = SH.read_bytes()
    data.decode("ascii")
    assert b"\r\n" not in data
    assert subprocess.run(["bash", "-n"], input=data, capture_output=True, timeout=60).returncode == 0


def run_sh(tree: Tree, *, bound: int = 60):
    command = [
        "bash", str(SH), "--wait-pid", str(dead_pid()), "--app", str(tree.app), "--staged", str(tree.staged),
        "--rollback", str(tree.rollback), "--failed", str(tree.failed), "--state", str(tree.state), "--target", TARGET,
        "--bound", str(bound), "--start-exe", sys.executable, "--start-arg", str(tree.app / "stub.py"),
    ]  # fmt: skip
    return subprocess.run(command, env=tree.env, capture_output=True, text=True, timeout=120, stdin=subprocess.DEVNULL)


@linux_only
def test_the_shell_helper_swaps_and_keeps_the_previous_build(tmp_path):
    tree = Tree(tmp_path, connect=True)
    result = run_sh(tree)
    assert result.returncode == 0, result.stdout + result.stderr
    assert tree.version(tree.app) == "new" and tree.version(tree.rollback) == "old" and not tree.staged.exists()
    assert tree.wait_runs(1) == ["new started"]


@linux_only
def test_the_shell_helper_rolls_back_a_build_that_never_connects(tmp_path):
    tree = Tree(tmp_path, connect=False)
    result = run_sh(tree, bound=3)
    assert result.returncode == 2, result.stdout + result.stderr
    assert tree.version(tree.app) == "old" and not tree.rollback.exists() and not tree.failed.exists()
    assert tree.result()["state"] == "rolled_back" and tree.result()["code"] == "no_reconnect"
    assert tree.wait_runs(2) == ["new started", "old started"]
