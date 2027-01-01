"""Auto-update of the Worker_Agent (spec worker-model-push-and-panel, Requirement 11).

The updater runs in temporary folders with a fake manifest server, a recorded swap and a stubbed signature check:
nothing here touches an installed worker, a scheduled task or the real state folder.
"""

from __future__ import annotations

import asyncio
import hashlib
import io
import json
import re
import subprocess
import threading
import zipfile
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from cli import auto_update as au
from cli import commands, state
from cli.agent import CAPABILITIES, VERSION, Agent, RuntimeSettings

REPO = Path(__file__).resolve().parents[2]
TAG = "windows-x64"
NEW = "1.2.0"


@pytest.fixture(autouse=True)
def isolated_state(tmp_path, monkeypatch):
    """The updater under test never reads or writes the real state folder and never uses a proxy of the machine."""
    monkeypatch.setenv("PLEIADES_WORKER_HOME", str(tmp_path / "state"))
    monkeypatch.delenv("PLEIADES_WORKER_APP_DIR", raising=False)
    (tmp_path / "state").mkdir()


# --- fixtures: a bundle, a manifest, a fetcher ------------------------------------------------


def make_zip(files: dict[str, bytes] | None = None, *, extra: dict[str, bytes] | None = None) -> bytes:
    members = files if files is not None else {
        "python/pleiades-worker.exe": b"MZ console",
        "python/pleiades-workerw.exe": b"MZ windowless",
        "python/python313.dll": b"dll",
        "python/Lib/site-packages/cli/__init__.py": b"x = 1\n",
    }
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, data in {**members, **(extra or {})}.items():
            zf.writestr(name, data)
    return buf.getvalue()


def manifest_for(data: bytes, version: str = NEW, tag: str = TAG) -> dict:
    return {
        "version": version,
        "bundles": [{"file": f"pleiades-worker-{version}-{tag}.zip", "sha256": hashlib.sha256(data).hexdigest(), "size": len(data)}],
    }


class FakeFetcher:
    def __init__(self, data: bytes, manifest: dict | None = None) -> None:
        self.data = data
        self.manifest = manifest if manifest is not None else manifest_for(data)
        self.manifest_calls = 0
        self.downloads: list[str] = []
        self.manifest_error: Exception | None = None
        self.download_error: Exception | None = None
        self.served = data  # what the download writes (a test may corrupt it)

    def get_manifest(self):
        self.manifest_calls += 1
        if self.manifest_error is not None:
            raise self.manifest_error
        return self.manifest

    def download(self, file, destination, expected_size):
        self.downloads.append(file)
        if self.download_error is not None:
            raise self.download_error
        destination.write_bytes(self.served)


class Harness:
    """An AutoUpdater on temporary folders with recorded side effects."""

    def __init__(self, tmp_path: Path, fetcher: FakeFetcher, *, signature=lambda staged: None) -> None:
        self.app = tmp_path / "Pleiades" / "worker" / "app"
        self.app.mkdir(parents=True)
        (self.app / "marker.txt").write_text("old build", "utf-8")
        self.layout = au.Layout.for_app(self.app)
        self.fetcher = fetcher
        self.sent: list[dict] = []
        self.launched: list[au.SwapPlan] = []
        self.stopped = 0
        self.sleeps: list[float] = []
        self.draining_calls: list[bool] = []
        self.jobs = 0
        self.blocked = False
        self.on_sleep = lambda seconds: None
        self.launch_error: OSError | None = None
        self.free = 10**12
        self.updater = au.AutoUpdater(
            version="1.1.0", send=self._send, blocked=lambda: self.blocked, running_jobs=lambda: self.jobs,
            set_draining=self.draining_calls.append, request_stop=self._stop, fetcher=fetcher, layout=self.layout, tag=TAG,
            launch_swap=self._launch, verify_signature=signature, free_bytes=lambda path: self.free,
            sleep=self._sleep, pid=4242,
        )  # fmt: skip

    async def _send(self, ws, message):
        self.sent.append(message)

    def _stop(self):
        self.stopped += 1

    def _launch(self, plan):
        if self.launch_error is not None:
            raise self.launch_error
        self.launched.append(plan)

    async def _sleep(self, seconds):
        self.sleeps.append(seconds)
        self.on_sleep(seconds)
        await asyncio.sleep(0)

    def policy(self, **message):
        asyncio.run(self.updater.on_policy(None, {"type": "policy", "models": [], **message}))

    def check(self) -> float:
        return asyncio.run(self.updater.check_once(None))

    def statuses(self) -> list[tuple[str, str | None, str | None]]:
        return [(m["state"], m.get("target_version"), m.get("code")) for m in self.sent if m["type"] == "agent_update_status"]

    def attempted(self):
        return state.load_config().get(au.SETTING_ATTEMPTED)

    def leftovers(self) -> list[str]:
        return sorted(p.name for p in self.layout.root.iterdir() if p.name != "app")


@pytest.fixture()
def h(tmp_path):
    return Harness(tmp_path, FakeFetcher(make_zip()))


# --- pure functions ---------------------------------------------------------------------------


def test_the_version_rule_orders_numbers_and_ignores_what_is_not_a_version():
    assert au.version_newer("1.10.0", "1.9.9") and not au.version_newer("1.9.9", "1.10.0")
    assert not au.version_newer("1.1", "1.1.0") and au.version_newer("1.1.0.1", "1.1")
    assert not au.version_newer("1.2.0-rc1", "1.1.0") and not au.version_newer("1.2.0", "latest")
    assert not au.version_newer(None, "1.0.0") and not au.version_newer("1.2.0", None)


def test_an_update_is_tried_once_per_version():
    assert au.update_allowed("1.1.0", "1.2.0", True, None)
    assert not au.update_allowed("1.1.0", "1.2.0", True, "1.2.0")  # that version was tried
    assert au.update_allowed("1.1.0", "1.3.0", True, "1.2.0")  # a newer one is a new chance
    assert not au.update_allowed("1.1.0", "1.2.0", False, None)  # the fleet switch is off
    assert not au.update_allowed("1.1.0", "1.1.0", True, None)


def test_the_backoff_starts_at_a_minute_doubles_and_stops_at_six_hours():
    delays = [au.backoff_seconds(n) for n in range(0, 12)]
    assert delays[:5] == [0, 60, 120, 240, 480]
    assert delays == sorted(delays) and max(delays) == 6 * 3600 and au.backoff_seconds(10**6) == 6 * 3600


@pytest.mark.parametrize(
    ("platform", "machine", "tag"),
    [("win32", "AMD64", "windows-x64"), ("linux", "x86_64", "linux-x64"), ("win32", "ARM64", None), ("darwin", "arm64", None)],
)
def test_the_platform_tag(platform, machine, tag):
    assert au.platform_tag(platform, machine) == tag


def test_the_timing_settings_of_the_policy_stay_inside_their_limits():
    assert au.clamp_seconds(900, 3600, 60, 86400) == 900
    for bad in (None, "900", 5, 10**9, True, 12.5):
        assert au.clamp_seconds(bad, 3600, 60, 86400) == 3600


def test_the_bundle_entry_of_the_manifest_must_be_plain_and_match_the_platform():
    good = {"file": f"pleiades-worker-{NEW}-{TAG}.zip", "sha256": "A" * 64, "size": 10}
    assert au.select_bundle({"bundles": [good]}, TAG) == au.BundleEntry(good["file"], "a" * 64, 10)
    assert au.select_bundle({"bundles": [good]}, "linux-x64") is None
    for broken in (
        {**good, "file": "../x-windows-x64.zip"}, {**good, "file": "a/b-windows-x64.zip"}, {**good, "file": "c:x-windows-x64.zip"},
        {**good, "sha256": "z" * 64}, {**good, "sha256": "a" * 63}, {**good, "size": 0}, {**good, "size": True},
        {**good, "size": au.MAX_BUNDLE_BYTES + 1}, {**good, "size": "10"}, "text", None,
    ):  # fmt: skip
        assert au.select_bundle({"bundles": [broken]}, TAG) is None
    assert au.select_bundle({"bundles": "no"}, TAG) is None and au.select_bundle(None, TAG) is None
    assert au.manifest_version({"version": "1.2.0"}) == "1.2.0" and au.manifest_version({"version": "1.2-rc"}) is None


@pytest.mark.parametrize("name", ["python/python.exe", "a", "dir/sub/file.txt", "python/Lib/a b.py"])
def test_a_plain_archive_name_is_accepted(name):
    assert au.safe_member(name)


@pytest.mark.parametrize("name", ["../x", "a/../../x", "/etc/x", "C:/x", "c:x", "a\\..\\x", "", "a\x00b"])
def test_an_archive_name_that_leaves_the_folder_is_refused(name):
    assert not au.safe_member(name)


def test_verify_download_needs_the_exact_size_and_sha256(tmp_path):
    data = b"bundle bytes"
    entry = au.BundleEntry("f.zip", hashlib.sha256(data).hexdigest(), len(data))
    path = tmp_path / "f.zip"
    path.write_bytes(data)
    assert au.verify_download(path, entry)
    path.write_bytes(data + b"x")
    assert not au.verify_download(path, entry)
    path.write_bytes(b"B" + data[1:])
    assert not au.verify_download(path, entry)
    assert not au.verify_download(tmp_path / "missing.zip", entry)


def test_extraction_refuses_an_entry_that_leaves_the_folder_and_a_link(tmp_path):
    for name, build in (
        ("slip", lambda: make_zip(extra={"../evil.txt": b"x"})),
        ("absolute", lambda: make_zip(extra={"/evil.txt": b"x"})),
        ("backslash", lambda: make_zip(extra={"a\\..\\evil.txt": b"x"})),
    ):
        archive = tmp_path / f"{name}.zip"
        archive.write_bytes(build())
        with pytest.raises(au.BundleError) as error:
            au.extract_bundle(archive, tmp_path / f"out-{name}")
        assert error.value.code == au.INVALID_BUNDLE
    link = io.BytesIO()
    with zipfile.ZipFile(link, "w") as zf:
        info = zipfile.ZipInfo("python/link")
        info.external_attr = 0o120777 << 16
        zf.writestr(info, "/etc/passwd")
    (tmp_path / "link.zip").write_bytes(link.getvalue())
    with pytest.raises(au.BundleError):
        au.extract_bundle(tmp_path / "link.zip", tmp_path / "out-link")
    (tmp_path / "not.zip").write_bytes(b"not an archive")
    with pytest.raises(au.BundleError):
        au.extract_bundle(tmp_path / "not.zip", tmp_path / "out-not")
    assert not (tmp_path / "evil.txt").exists()


def test_a_good_bundle_is_extracted_and_its_layout_checked(tmp_path):
    (tmp_path / "ok.zip").write_bytes(make_zip())
    au.extract_bundle(tmp_path / "ok.zip", tmp_path / "out")
    assert au.verify_layout(tmp_path / "out", TAG)
    (tmp_path / "out" / "python" / "pleiades-workerw.exe").unlink()
    assert not au.verify_layout(tmp_path / "out", TAG)


# --- a full update, up to the swap ------------------------------------------------------------


def test_a_newer_manifest_is_downloaded_verified_staged_drained_and_handed_to_the_swap(h):
    h.policy(update_bound_seconds=120)
    h.jobs = 2
    h.on_sleep = lambda seconds: setattr(h, "jobs", 0) if seconds == au.DRAIN_POLL_SECONDS else None
    h.check()
    assert h.fetcher.downloads == [f"pleiades-worker-{NEW}-{TAG}.zip"]
    assert au.verify_layout(h.layout.staged, TAG) and not h.layout.downloads.exists()  # unpacked, archive removed
    assert h.draining_calls == [True]  # no new job from here on
    (plan,) = h.launched
    assert (plan.target, plan.bound_seconds, plan.wait_pid, plan.layout) == (NEW, 120, 4242, h.layout)
    assert h.stopped == 1 and h.statuses() == [("updating", NEW, None)]
    assert h.attempted() == NEW
    pending = json.loads((state.state_dir() / au.PENDING_FILE).read_text("utf-8"))
    assert pending["target"] == NEW and pending["previous"] == "1.1.0" and pending["bound_seconds"] == 120
    assert (h.app / "marker.txt").read_text("utf-8") == "old build"  # the running folder is not touched here


def test_nothing_is_done_while_the_fleet_switch_is_off(h):
    h.policy(auto_update_enabled=False)
    assert h.check() == au.DEFAULT_CHECK_SECONDS
    assert h.fetcher.manifest_calls == 0 and h.fetcher.downloads == [] and h.launched == []


def test_nothing_is_done_before_the_first_policy(h):
    assert h.updater.enabled is False
    h.check()
    assert h.fetcher.manifest_calls == 0


def test_a_manifest_that_is_not_newer_downloads_nothing(h):
    h.policy()
    for version in ("1.1.0", "1.0.0"):
        h.fetcher.manifest = manifest_for(h.fetcher.data, version)
        h.check()
    assert h.fetcher.downloads == [] and h.launched == [] and h.statuses() == []


def test_a_manifest_without_a_bundle_for_this_platform_counts_as_a_failed_check(h):
    h.policy()
    h.fetcher.manifest = manifest_for(h.fetcher.data, tag="linux-x64")
    assert h.check() == au.backoff_seconds(1)
    assert h.fetcher.downloads == [] and h.attempted() is None


# --- verification failures --------------------------------------------------------------------


def test_a_corrupt_download_is_discarded_and_the_version_is_not_tried_again(h):
    h.policy()
    h.fetcher.served = b"X" + h.fetcher.data[1:]  # one byte changed
    assert h.check() == au.DEFAULT_CHECK_SECONDS
    assert h.statuses() == [("failed", NEW, au.CHECKSUM_MISMATCH)]
    assert h.leftovers() == [] and h.launched == [] and h.stopped == 0 and h.attempted() == NEW
    assert h.fetcher.downloads == [f"pleiades-worker-{NEW}-{TAG}.zip"]
    h.check()
    assert len(h.fetcher.downloads) == 1  # one attempt per version, no second download
    h.fetcher.manifest = manifest_for(h.fetcher.data, "1.3.0")
    h.fetcher.served = h.fetcher.data
    h.check()
    assert len(h.fetcher.downloads) == 2 and h.statuses()[-1] == ("updating", "1.3.0", None)  # a newer version is a new chance


def test_a_truncated_download_is_discarded_too(h):
    h.policy()
    h.fetcher.served = h.fetcher.data[:-5]
    h.check()
    assert h.statuses() == [("failed", NEW, au.CHECKSUM_MISMATCH)] and h.leftovers() == []


def test_a_bundle_with_a_bad_signature_is_discarded(tmp_path):
    h = Harness(tmp_path, FakeFetcher(make_zip()), signature=lambda staged: au.SIGNATURE_INVALID)
    h.policy()
    h.check()
    assert h.statuses() == [("failed", NEW, au.SIGNATURE_INVALID)]
    assert h.leftovers() == [] and h.launched == [] and h.attempted() == NEW


def test_the_signature_check_sees_the_extracted_folder(tmp_path):
    seen = []
    h = Harness(tmp_path, FakeFetcher(make_zip()), signature=lambda staged: seen.append(au.verify_layout(staged, TAG)))
    h.policy()
    h.check()
    assert seen == [True] and h.launched


@pytest.mark.parametrize(
    "data",
    [make_zip({"python/readme.txt": b"no interpreter"}), make_zip(extra={"../evil.txt": b"x"}), b"not an archive at all"],
    ids=["no-interpreter", "zip-slip", "not-a-zip"],
)
def test_a_bundle_that_is_not_a_worker_bundle_is_discarded(tmp_path, data):
    h = Harness(tmp_path, FakeFetcher(data))
    h.policy()
    h.check()
    assert h.statuses() == [("failed", NEW, au.INVALID_BUNDLE)] and h.leftovers() == [] and h.launched == []
    assert not (tmp_path / "Pleiades" / "evil.txt").exists() and not (tmp_path / "evil.txt").exists()


def test_an_update_without_room_on_the_disk_is_refused_before_any_download(h):
    h.policy()
    h.free = 1000
    h.check()
    assert h.statuses() == [("failed", NEW, au.DISK_SPACE)] and h.fetcher.downloads == []


def test_a_swap_that_cannot_start_ends_the_attempt_and_reopens_the_slots(h):
    h.policy()
    h.launch_error = OSError("no shell")
    h.check()
    assert h.statuses() == [("failed", NEW, au.SWAP_NOT_STARTED)]
    assert h.draining_calls == [True, False] and h.stopped == 0
    assert not (state.state_dir() / au.PENDING_FILE).exists() and h.leftovers() == [] and h.attempted() == NEW


# --- idle gate --------------------------------------------------------------------------------


def test_no_update_is_installed_while_a_push_or_a_job_runs(h):
    h.policy()
    states = {"blocked": 3}
    h.blocked = True

    def on_sleep(seconds):
        if seconds == au.BUSY_POLL_SECONDS:
            states["blocked"] -= 1
            assert h.launched == [] and h.draining_calls == []  # the slots stay open while a push runs
            if states["blocked"] == 0:
                h.blocked = False
                h.jobs = 2
        elif seconds == au.DRAIN_POLL_SECONDS:
            assert h.launched == [] and h.draining_calls == [True]  # draining: no new job, the old ones finish
            h.jobs -= 1

    h.on_sleep = on_sleep
    h.check()
    assert states["blocked"] == 0 and h.jobs == 0 and len(h.launched) == 1
    assert h.sleeps.count(au.BUSY_POLL_SECONDS) == 3 and h.sleeps.count(au.DRAIN_POLL_SECONDS) == 2


def test_switching_the_fleet_off_while_waiting_drops_the_staged_update(h):
    h.policy()
    h.blocked = True
    h.on_sleep = lambda seconds: setattr(h.updater, "enabled", False)  # a new policy arrives
    h.check()
    assert h.launched == [] and h.updater.staged is None and h.leftovers() == []


def test_jobs_that_do_not_end_in_time_keep_the_staged_update_for_later(h):
    h.policy()
    h.jobs = 1
    assert h.check() == au.DEFAULT_CHECK_SECONDS
    assert h.launched == [] and h.draining_calls == [True, False]  # the slots reopen
    assert au.verify_layout(h.layout.staged, TAG) and h.updater.staged is not None
    h.jobs = 0
    h.check()
    assert len(h.launched) == 1 and len(h.fetcher.downloads) == 1  # the same staged copy, no second download


# --- backoff and one attempt per version ------------------------------------------------------


def test_failed_checks_back_off_and_a_good_one_resets_the_delay(h):
    h.policy()
    h.fetcher.manifest_error = au.FetchError("down")
    assert [h.check() for _ in range(4)] == [60, 120, 240, 480]
    h.fetcher.manifest_error = None
    h.fetcher.manifest = manifest_for(h.fetcher.data, "1.1.0")
    assert h.check() == au.DEFAULT_CHECK_SECONDS and h.updater.failures == 0
    assert h.attempted() is None and h.statuses() == []  # a failed check is not an attempt, nothing is reported


def test_a_failed_download_backs_off_without_using_the_attempt_of_that_version(h):
    h.policy()
    h.fetcher.download_error = au.FetchError("reset")
    assert [h.check() for _ in range(3)] == [60, 120, 240]
    assert h.attempted() is None and h.statuses() == [] and h.leftovers() == []
    h.fetcher.download_error = None
    h.check()
    assert len(h.launched) == 1  # it works once the network does


def test_an_unexpected_error_in_the_loop_is_logged_and_backs_off(h):
    h.policy()
    h.fetcher.manifest_error = RuntimeError("boom")

    async def loop():
        task = asyncio.create_task(h.updater.run(None))
        await asyncio.sleep(0.05)
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)

    asyncio.run(loop())
    assert h.updater.failures >= 1 and au.backoff_seconds(1) in h.sleeps


def test_the_loop_waits_for_the_policy_of_each_connection(h):
    async def scenario():
        task = asyncio.create_task(h.updater.run(None))
        await asyncio.sleep(0.02)
        assert h.fetcher.manifest_calls == 0  # no policy yet
        await h.updater.on_policy(None, {"type": "policy", "models": []})
        await asyncio.sleep(0.02)
        first = h.fetcher.manifest_calls
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        h.updater.new_session()
        task = asyncio.create_task(h.updater.run(None))
        await asyncio.sleep(0.02)
        assert h.fetcher.manifest_calls == first  # a new connection waits for its own policy
        await h.updater.on_policy(None, {"type": "policy", "models": []})
        await asyncio.sleep(0.02)
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        return first

    first = asyncio.run(scenario())
    assert first >= 1 and h.fetcher.manifest_calls > first


def test_an_install_that_cannot_use_the_swap_does_nothing(tmp_path):
    h = Harness(tmp_path, FakeFetcher(make_zip()))
    h.updater._layout = None
    h.policy()
    assert h.check() == au.DEFAULT_CHECK_SECONDS and h.fetcher.manifest_calls == 0


# --- start-up markers -------------------------------------------------------------------------


def write(name: str, body: dict) -> None:
    (state.state_dir() / name).write_text(json.dumps(body), "utf-8")


def test_the_new_build_confirms_after_the_gateway_accepts_it_and_reports_current(h):
    h.updater.version = NEW
    write(au.PENDING_FILE, {"target": NEW, "previous": "1.1.0", "bound_seconds": 300})
    h.updater.startup()
    assert not (state.state_dir() / au.OK_FILE).exists()  # started is not connected
    h.policy()
    ok = json.loads((state.state_dir() / au.OK_FILE).read_text("utf-8"))
    assert ok["target"] == NEW and not (state.state_dir() / au.PENDING_FILE).exists()
    assert h.statuses() == [("current", NEW, None)]
    h.policy()
    assert h.statuses() == [("current", NEW, None)]  # reported once


def test_the_restored_build_reports_the_rollback_with_the_code_of_the_helper(h):
    write(au.PENDING_FILE, {"target": NEW, "previous": "1.1.0", "bound_seconds": 60})
    write(au.RESULT_FILE, {"state": "rolled_back", "target": NEW, "code": "no_reconnect"})
    h.updater.startup()
    h.policy()
    assert h.statuses() == [("rolled_back", NEW, "no_reconnect")]
    assert not (state.state_dir() / au.PENDING_FILE).exists() and not (state.state_dir() / au.RESULT_FILE).exists()


def test_a_swap_that_failed_before_changing_anything_is_reported_as_failed(h):
    write(au.RESULT_FILE, {"state": "failed", "target": NEW, "code": "swap_failed"})
    h.updater.startup()
    h.policy()
    assert h.statuses() == [("failed", NEW, "swap_failed")]


def test_a_pending_marker_without_a_result_means_the_new_build_never_came_back(h):
    write(au.PENDING_FILE, {"target": NEW})
    h.updater.startup()
    h.policy()
    assert h.statuses() == [("rolled_back", NEW, "no_reconnect")]


def test_the_report_waits_for_a_connection_that_works(h):
    write(au.RESULT_FILE, {"state": "rolled_back", "target": NEW, "code": "no_reconnect"})
    h.updater.startup()
    assert h.statuses() == []  # nothing is sent before a policy arrives
    h.policy()
    assert len(h.statuses()) == 1


def test_start_up_removes_what_a_crash_left_behind_but_not_what_a_swap_needs(h):
    for folder in (h.layout.staged, h.layout.failed, h.layout.downloads):
        folder.mkdir()
        (folder / "x").write_text("x", "utf-8")
    h.updater.startup()
    assert h.leftovers() == []
    h.layout.staged.mkdir()
    write(au.PENDING_FILE, {"target": NEW})
    h.updater.startup()
    assert h.layout.staged.exists()  # a swap may be about to use it


# --- the swap command -------------------------------------------------------------------------


def test_the_swap_helper_starts_without_a_window_and_with_separate_arguments(h, monkeypatch):
    captured = {}

    def fake_popen(command, **kwargs):
        captured["command"], captured["kwargs"] = command, kwargs

    monkeypatch.setattr(subprocess, "Popen", fake_popen)
    plan = au.SwapPlan(h.layout, NEW, 90, 4242, state.state_dir())
    au.launch_windows_swap(plan)
    command, kwargs = captured["command"], captured["kwargs"]
    assert command[0].lower().endswith("powershell.exe") and "-NonInteractive" in command and "-File" in command
    script = Path(command[command.index("-File") + 1])
    assert script.parent == h.layout.downloads and script.read_text("utf-8").startswith("<#")  # copied outside app/
    for flag, value in (("-WaitPid", "4242"), ("-AppDir", str(h.layout.app)), ("-StagedDir", str(h.layout.staged)),
                        ("-RollbackDir", str(h.layout.rollback)), ("-FailedDir", str(h.layout.failed)),
                        ("-StateDir", str(state.state_dir())), ("-Target", NEW), ("-BoundSeconds", "90"),
                        ("-TaskName", au.TASK_NAME)):  # fmt: skip
        assert command[command.index(flag) + 1] == value
    assert "-StartExe" not in command  # only tests start a stub instead of the task
    assert kwargs.get("shell") is not True and kwargs["stdin"] is subprocess.DEVNULL
    assert kwargs["creationflags"] & au.NO_WINDOW == au.NO_WINDOW and kwargs["cwd"] == str(h.layout.root)


def test_the_task_name_is_the_one_the_installer_and_the_cli_use():
    assert au.TASK_NAME == commands.SERVICE_NAME
    assert f"$TaskName = '{au.TASK_NAME}'" in (REPO / "worker" / "install" / "templates" / "install.ps1").read_text("utf-8")


# --- the real HTTP client ---------------------------------------------------------------------


class _Server(ThreadingHTTPServer):
    def __init__(self, routes: dict[str, tuple[int, bytes]]) -> None:
        self.routes = routes
        self.seen: list[str] = []

        class Handler(BaseHTTPRequestHandler):
            def do_GET(inner):  # noqa: N805
                self.seen.append(inner.path)
                status, body = self.routes.get(inner.path, (404, b""))
                inner.send_response(status)
                inner.send_header("Content-Length", str(len(body)))
                inner.end_headers()
                inner.wfile.write(body)

            def log_message(inner, *args):  # noqa: N805
                pass

        super().__init__(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.serve_forever, daemon=True).start()

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.server_port}"


@pytest.fixture()
def server():
    s = _Server({})
    try:
        yield s
    finally:
        s.shutdown()
        s.server_close()


def test_the_http_fetcher_reads_the_manifest_and_streams_the_bundle(server, tmp_path, monkeypatch):
    monkeypatch.setattr("cli.proxy.server_proxy_url", lambda url: None)
    data = make_zip()
    server.routes.update({au.MANIFEST_PATH: (200, json.dumps(manifest_for(data)).encode()), au.BUNDLE_PREFIX + "b.zip": (200, data)})
    fetcher = au.HttpFetcher(server.url)
    assert fetcher.get_manifest()["version"] == NEW
    fetcher.download("b.zip", tmp_path / "b.zip", len(data))
    assert (tmp_path / "b.zip").read_bytes() == data
    assert server.seen == [au.MANIFEST_PATH, au.BUNDLE_PREFIX + "b.zip"]  # no token, no other address


def test_the_http_fetcher_refuses_a_bad_status_a_bad_body_and_a_bundle_larger_than_declared(server, tmp_path, monkeypatch):
    monkeypatch.setattr("cli.proxy.server_proxy_url", lambda url: None)
    fetcher = au.HttpFetcher(server.url)
    with pytest.raises(au.FetchError):
        fetcher.get_manifest()  # 404
    server.routes[au.MANIFEST_PATH] = (200, b"not json")
    with pytest.raises(au.FetchError):
        fetcher.get_manifest()
    server.routes[au.MANIFEST_PATH] = (200, b"[1, 2]")
    with pytest.raises(au.FetchError):
        fetcher.get_manifest()
    server.routes[au.MANIFEST_PATH] = (200, b" " * (au.MAX_MANIFEST_BYTES + 1))
    with pytest.raises(au.FetchError):
        fetcher.get_manifest()
    server.routes[au.BUNDLE_PREFIX + "big.zip"] = (200, b"x" * 100)
    with pytest.raises(au.FetchError):
        fetcher.download("big.zip", tmp_path / "big.zip", 10)
    with pytest.raises(au.FetchError):
        fetcher.download("../escape.zip", tmp_path / "e.zip", 10)
    with pytest.raises(au.FetchError):
        fetcher.download("missing.zip", tmp_path / "m.zip", 10)


# --- the agent --------------------------------------------------------------------------------


def test_the_agent_version_is_the_version_of_the_worker_package_and_of_the_bundle_script():
    declared = re.search(r'^version\s*=\s*"([^"]+)"', (REPO / "worker" / "pyproject.toml").read_text("utf-8"), re.MULTILINE)
    assert declared and declared.group(1) == VERSION
    import importlib.util

    spec = importlib.util.spec_from_file_location("build_worker_bundle", REPO / "scripts" / "build-worker-bundle.py")
    build = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(build)
    assert build.stamped_version() == VERSION == build.worker_version() == build.agent_version()
    manifest = build.build_manifest(build.stamped_version(), {f"pleiades-worker-{VERSION}-windows-x64.zip": b"x"})
    assert manifest["version"] == VERSION  # the Bundle_Manifest carries the number the agent reports


def test_the_bundle_script_refuses_to_build_when_the_two_versions_differ(monkeypatch):
    import importlib.util

    spec = importlib.util.spec_from_file_location("build_worker_bundle", REPO / "scripts" / "build-worker-bundle.py")
    build = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(build)
    monkeypatch.setattr(build, "agent_version", lambda: "1.0.0")
    with pytest.raises(SystemExit) as error:
        build.stamped_version()
    assert "raise both to the same number" in str(error.value)


def test_the_agent_of_this_build_is_newer_than_the_previous_one_and_the_helpers_ship_in_the_bundle():
    assert au.version_newer(VERSION, "1.0.0")  # the version of the commit before auto-update
    for name in ("pleiades-worker-swap.ps1", "pleiades-worker-swap.sh"):
        assert (REPO / "worker" / "cli" / "swap" / name).is_file()  # `cli/` goes into the bundle whole


def test_an_agent_outside_a_windows_bundle_install_does_not_update(tmp_path):
    agent = Agent("http://127.0.0.1:1", "t", "w", RuntimeSettings(runtime="ollama"))
    assert agent._updater._layout is None  # running from a development environment, not from <app>\python\
    assert "auto_update" in CAPABILITIES


def test_the_agent_reports_a_busy_state_while_a_push_an_allocation_or_a_measurement_runs():
    agent = Agent("http://127.0.0.1:1", "t", "w", RuntimeSettings(runtime="ollama"))
    assert agent._update_blocked() is False
    agent._model_ops.pushing = lambda: "qwen3:8b"
    assert agent._update_blocked() is True
    agent._model_ops.pushing = lambda: None
    agent._measuring = lambda: True
    assert agent._update_blocked() is True
    agent._measuring = lambda: False

    async def pending():
        agent._allocation_task = asyncio.create_task(asyncio.sleep(5))
        blocked = agent._update_blocked()
        agent._allocation_task.cancel()
        await asyncio.gather(agent._allocation_task, return_exceptions=True)
        return blocked

    assert asyncio.run(pending()) is True


def test_draining_closes_the_slots_without_pausing():
    from cli.owner_use import ready_capacity

    agent = Agent("http://127.0.0.1:1", "t", "w", RuntimeSettings(runtime="ollama"))
    agent._last_capacity = (1, False)
    agent._set_draining(True)
    assert agent._draining and agent._last_capacity is None  # the next control tick sends a new ready
    assert ready_capacity(False, False, agent._swapping or agent._draining, 4, 1) == 0
    agent._set_draining(False)
    assert ready_capacity(False, False, agent._swapping or agent._draining, 4, 1) == 3


def test_a_push_is_refused_with_a_code_while_an_update_drains():
    from cli.model_push import ModelOperations

    sent: list[dict] = []

    async def send(ws, message):
        sent.append(message)

    ops = ModelOperations(
        ollama_url="http://127.0.0.1:1", send=send, pull_lock=asyncio.Lock(), is_busy=lambda m: False, is_allocated=lambda m: False
    )
    asyncio.run(ops.refuse_push(None, {"type": "model_push", "model": "qwen3:8b"}, "worker_updating"))
    assert sent == [{"type": "model_push_result", "model": "qwen3:8b", "status": "failed", "code": "worker_updating"}]


def test_the_linux_swap_helper_runs_as_its_own_user_unit_with_separate_arguments(h, monkeypatch):
    calls = []
    monkeypatch.setattr(au.shutil, "which", lambda name: "/usr/bin/systemd-run")
    monkeypatch.setattr(subprocess, "run", lambda command, **kwargs: calls.append((command, kwargs)))
    plan = au.SwapPlan(h.layout, NEW, 90, 4242, state.state_dir())
    au.launch_linux_swap(plan)
    command, kwargs = calls[0]
    assert command[:3] == ["/usr/bin/systemd-run", "--user", "--quiet"] and "--collect" in command
    script = Path(command[command.index("bash") + 1])
    assert script.parent == h.layout.downloads and script.read_text("utf-8").startswith("#!/usr/bin/env bash")
    for flag, value in (("--wait-pid", "4242"), ("--app", str(h.layout.app)), ("--staged", str(h.layout.staged)),
                        ("--rollback", str(h.layout.rollback)), ("--failed", str(h.layout.failed)),
                        ("--state", str(state.state_dir())), ("--target", NEW), ("--bound", "90"),
                        ("--unit", "pleiades-worker.service")):  # fmt: skip
        assert command[command.index(flag, command.index("bash")) + 1] == value
    assert "--user-manager" in command and "--start-exe" not in command
    assert kwargs.get("shell") is not True and kwargs["check"] is True


def test_a_failed_systemd_run_is_a_swap_that_could_not_start(h, monkeypatch):
    def failing(command, **kwargs):
        raise subprocess.CalledProcessError(1, command)
    monkeypatch.setattr(au.shutil, "which", lambda name: "/usr/bin/systemd-run")
    monkeypatch.setattr(subprocess, "run", failing)
    with pytest.raises(OSError):
        au.launch_linux_swap(au.SwapPlan(h.layout, NEW, 90, 1, state.state_dir()))


def test_the_linux_layout_is_found_only_where_the_account_can_rename_the_app_folder(tmp_path, monkeypatch):
    monkeypatch.delenv("PLEIADES_WORKER_APP_DIR", raising=False)
    monkeypatch.setattr(au, "_on_linux", lambda: True)
    app = tmp_path / "share" / "app"
    (app / "python" / "bin").mkdir(parents=True)
    monkeypatch.setattr(au.sys, "executable", str(app / "python" / "bin" / "python3"))
    layout = au.detect_layout()
    assert layout is not None and layout.app == app and layout.staged == tmp_path / "share" / "app.staged"
    monkeypatch.setattr(au.os, "access", lambda path, mode: False)  # the system install: owned by root
    assert au.detect_layout() is None


def test_the_linux_updater_runs_only_for_the_user_mode_install(tmp_path, monkeypatch):
    app = tmp_path / "share" / "app"
    (app / "python" / "bin").mkdir(parents=True)
    monkeypatch.delenv("PLEIADES_WORKER_APP_DIR", raising=False)
    monkeypatch.setattr(au, "_on_linux", lambda: True)
    monkeypatch.setattr(au, "platform_tag", lambda *a, **k: "linux-x64")
    monkeypatch.setattr(au.sys, "executable", str(app / "python" / "bin" / "python3"))
    make = lambda: au.default_updater(  # noqa: E731
        version="1.0", server_url="http://127.0.0.1:1", send=None, blocked=None, running_jobs=None,
        set_draining=None, request_stop=None)
    monkeypatch.delenv(au.INSTALL_MODE_ENV, raising=False)
    assert make()._layout is None  # no marker: treated like the system install
    monkeypatch.setenv(au.INSTALL_MODE_ENV, "user")
    updater = make()
    assert updater._layout is not None and updater._tag == "linux-x64"
    assert updater._launch_swap is au.launch_linux_swap and updater._verify_signature(app) is None
