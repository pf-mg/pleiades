"""Logging of the agent.

With a console (``pleiades-worker.exe``, Linux service, development) the agent logs to stderr. Without one
(``pleiades-workerw.exe``, the windowless ``pythonw.exe``, where ``sys.stdout`` and ``sys.stderr`` are
``None``) it logs to a rotating file, ``<state dir>/logs/worker.log``, and anything written to the missing
streams goes to that file as well, so nothing crashes on ``print`` and tracebacks are not lost.

The log holds what the agent already logs: runtime status, connection state, job counts and errors. It never
holds prompts, answers, tokens or registration codes.
"""
from __future__ import annotations

import logging
import logging.handlers
import sys
from pathlib import Path

from . import state

LOG_DIR_NAME = "logs"
LOG_FILE_NAME = "worker.log"
LOG_MAX_BYTES = 1_000_000
LOG_BACKUP_COUNT = 3
LOG_FORMAT = "%(asctime)s %(levelname)s %(name)s: %(message)s"


def log_path() -> Path:
    return state.state_dir() / LOG_DIR_NAME / LOG_FILE_NAME


class _LogStream:
    """Stand-in for a missing ``sys.stdout``/``sys.stderr``: whole lines go to the log."""

    def __init__(self, logger: logging.Logger, level: int) -> None:
        self._logger = logger
        self._level = level
        self._pending = ""

    def write(self, text: str) -> int:
        self._pending += str(text)
        *lines, self._pending = self._pending.split("\n")
        for line in lines:
            if line.strip():
                self._logger.log(self._level, line.rstrip())
        return len(text)

    def flush(self) -> None:
        if self._pending.strip():
            self._logger.log(self._level, self._pending.rstrip())
        self._pending = ""

    def isatty(self) -> bool:
        return False

    def writable(self) -> bool:
        return True

    encoding = "utf-8"
    errors = "replace"


def configure_logging() -> Path | None:
    """Set up logging for ``run``. Returns the log file when the agent has no console, else ``None``."""
    root = logging.getLogger()
    root.setLevel(logging.INFO)
    formatter = logging.Formatter(LOG_FORMAT)
    path: Path | None = None
    if sys.stderr is None or sys.stdout is None:
        path = log_path()
        try:
            state.ensure_state_dir()
            path.parent.mkdir(parents=True, exist_ok=True)
            handler: logging.Handler = logging.handlers.RotatingFileHandler(
                path, maxBytes=LOG_MAX_BYTES, backupCount=LOG_BACKUP_COUNT, encoding="utf-8"
            )
        except OSError:
            handler = logging.NullHandler()  # no place to write: stay silent rather than crash
        handler.setFormatter(formatter)
        root.addHandler(handler)
        if sys.stdout is None:
            sys.stdout = _LogStream(logging.getLogger("pleiades.stdout"), logging.INFO)  # type: ignore[assignment]
        if sys.stderr is None:
            sys.stderr = _LogStream(logging.getLogger("pleiades.stderr"), logging.ERROR)  # type: ignore[assignment]

        def _excepthook(kind, value, trace):  # pragma: no cover - last resort for a windowless process
            logging.getLogger("pleiades.worker").critical("Unhandled error", exc_info=(kind, value, trace))

        sys.excepthook = _excepthook
    else:
        handler = logging.StreamHandler(sys.stderr)
        handler.setFormatter(formatter)
        root.addHandler(handler)
    logging.getLogger("httpx").setLevel(logging.WARNING)
    return path
