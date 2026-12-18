"""Logging of the agent without a console (pleiades-workerw.exe = pythonw.exe: stdout and stderr are None)."""
from __future__ import annotations

import logging
import subprocess
import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "worker"))

from cli import logsetup, procflags  # noqa: E402


@pytest.fixture
def clean_logging(monkeypatch):
    root = logging.getLogger()
    before = list(root.handlers), root.level
    monkeypatch.setattr(sys, "excepthook", sys.excepthook)
    yield
    for handler in list(root.handlers):
        if handler not in before[0]:
            root.removeHandler(handler)
            handler.close()
    root.setLevel(before[1])


def test_without_console_the_agent_logs_to_a_rotating_file(tmp_path, monkeypatch, clean_logging):
    monkeypatch.setenv("PLEIADES_WORKER_HOME", str(tmp_path / "state"))
    monkeypatch.setattr(sys, "stdout", None)
    monkeypatch.setattr(sys, "stderr", None)

    path = logsetup.configure_logging()

    assert path == tmp_path / "state" / "logs" / "worker.log"
    logging.getLogger("pleiades.worker").info("hello from the agent")
    print("printed with no stdout")  # must not crash, and goes to the log
    print("printed to stderr", file=sys.stderr)
    for handler in logging.getLogger().handlers:
        handler.flush()
    text = path.read_text("utf-8")
    assert "hello from the agent" in text and "printed with no stdout" in text and "printed to stderr" in text
    rotating = [h for h in logging.getLogger().handlers if isinstance(h, logging.handlers.RotatingFileHandler)]
    assert rotating and 0 < rotating[0].maxBytes <= 10_000_000 and rotating[0].backupCount >= 1


def test_with_console_the_agent_logs_to_stderr_and_writes_no_file(tmp_path, monkeypatch, clean_logging):
    monkeypatch.setenv("PLEIADES_WORKER_HOME", str(tmp_path / "state"))

    assert logsetup.configure_logging() is None
    assert not (tmp_path / "state" / "logs").exists()


def test_unwritable_log_location_does_not_crash(tmp_path, monkeypatch, clean_logging):
    blocker = tmp_path / "state"
    blocker.write_text("a file, not a folder")
    monkeypatch.setenv("PLEIADES_WORKER_HOME", str(blocker))
    monkeypatch.setattr(sys, "stdout", None)
    monkeypatch.setattr(sys, "stderr", None)

    logsetup.configure_logging()
    logging.getLogger("pleiades.worker").info("goes nowhere")


def test_child_processes_get_no_console_window_flag():
    if sys.platform == "win32":
        assert procflags.NO_WINDOW == subprocess.CREATE_NO_WINDOW
    else:
        assert procflags.NO_WINDOW == 0
