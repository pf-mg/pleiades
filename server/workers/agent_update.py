"""Worker_Agent auto-update, Gateway side (spec worker-model-push-and-panel, Requirement 11).

The Gateway does not drive an update. The Worker_Agent checks the Bundle_Manifest on the worker port, downloads,
verifies, stages and swaps by itself (``worker/cli/auto_update.py``). The Gateway does four things:

* serves the Bundle_Manifest (``server/workers/install.py``) and the ``policy`` flag that turns the fleet
  Auto_Update on or off (``server/workers/hub.py``);
* decides "newer", "outdated" and the Update_State with the pure functions below, so property tests cover them;
* records every ``agent_update_status`` message in ``update_attempts`` and writes one system audit event for the
  end of each attempt;
* answers the Panel (``GET /pleiades/admin/agent-update`` and ``.../workers/{worker_id}/agent-update``).

Version rule. A version is up to four numeric components separated by dots (``1.1.0``, ``1.1.0.7``). Components
are compared as numbers, a missing trailing component is zero (``1.1`` equals ``1.1.0``), and anything else
(``1.1.0-rc1``, ``v1.1``, an empty text, a non-ASCII digit) is unparseable and never counts as newer. The version
of a Worker_Bundle is the one in ``worker/pyproject.toml``, which ``cli.agent.VERSION`` repeats and
``scripts/build-worker-bundle.py`` checks, so a changed worker must raise that number to reach the fleet.
"""

from __future__ import annotations

import asyncio
import json
import logging
import re
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Iterable, Mapping, Optional, Protocol

from server.audit import AuditEvent, AuditSink, log_sink
from server.workers import protocol as proto

logger = logging.getLogger("pleiades.agent_update")

# Update_State of a worker, as the Panel shows it (the ``workers.update_state`` constraint lists the same values).
CURRENT = "current"
OUTDATED = "outdated"
UPDATING = "updating"
FAILED = "failed"
ROLLED_BACK = "rolled_back"
DISABLED = "disabled"
UPDATE_STATES = (CURRENT, OUTDATED, UPDATING, FAILED, ROLLED_BACK, DISABLED)

# Codes of an attempt that the Gateway closes by itself.
CODE_UPDATED = "updated"
CODE_NO_RECONNECT = "no_reconnect"

DEFAULT_CHECK_SECONDS = 3600  # the agent checks the manifest every hour (Requirement 11.1)
DEFAULT_BOUND_SECONDS = 300  # the updated agent must connect within five minutes (Requirement 11.6)
UNKNOWN_TARGET = "unknown"

_VERSION = re.compile(r"[0-9]{1,9}(?:\.[0-9]{1,9}){0,3}")


# --- pure functions ---------------------------------------------------------------------------------


def parse_version(raw: object) -> Optional[tuple[int, ...]]:
    """The numeric components of ``raw`` without trailing zeros, or ``None`` when it is not a version."""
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
    """True when ``candidate`` is a higher version than ``current``. An unparseable value on either side gives False."""
    new, old = parse_version(candidate), parse_version(current)
    return new is not None and old is not None and new > old


@dataclass(frozen=True)
class ReportedUpdate:
    """The last attempt of a worker: the state it reported and the version it aimed at."""

    state: str
    target_version: Optional[str]


def update_state(
    agent_version: Optional[str],
    manifest_version: Optional[str],
    fleet_enabled: bool,
    reported: Optional[ReportedUpdate] = None,
) -> str:
    """The Update_State of a worker.

    * Not older than the Bundle_Manifest (or either version unparseable): ``current``.
    * Older, and the last attempt aimed at the manifest version or above: that attempt decides
      (``updating``, ``failed`` or ``rolled_back``). A ``failed`` or ``rolled_back`` attempt against a version
      stays until the manifest names a higher one (Requirement 11.8).
    * Older, no such attempt: ``disabled`` while the fleet Auto_Update is off, else ``outdated``.
    """
    if not version_newer(manifest_version, agent_version):
        return CURRENT
    if reported is not None and reported.state in (UPDATING, FAILED, ROLLED_BACK):
        target = parse_version(reported.target_version)
        manifest = parse_version(manifest_version)
        if target is not None and manifest is not None and target >= manifest:
            return reported.state
    return OUTDATED if fleet_enabled else DISABLED


def is_outdated(agent_version: Optional[str], manifest_version: Optional[str]) -> bool:
    """The Panel marks a worker "outdated" whenever its version is older, also while Auto_Update is off (11.14)."""
    return version_newer(manifest_version, agent_version)


def update_allowed(
    agent_version: Optional[str],
    manifest_version: Optional[str],
    fleet_enabled: bool,
    last_attempted_version: Optional[str] = None,
) -> bool:
    """May the agent try an update now: enabled, the manifest is newer, and that version was not tried yet."""
    if not fleet_enabled or not version_newer(manifest_version, agent_version):
        return False
    if last_attempted_version is not None and parse_version(last_attempted_version) is not None:
        return version_newer(manifest_version, last_attempted_version)
    return True


# --- records and stores -----------------------------------------------------------------------------


@dataclass(frozen=True)
class UpdateAttempt:
    """One row of ``pleiades.update_attempts``."""

    id: int
    worker_id: str
    target_version: str
    state: str
    result_code: Optional[str]
    started_at: datetime
    finished_at: Optional[datetime]

    @property
    def open(self) -> bool:
        return self.finished_at is None

    def body(self) -> dict[str, Any]:
        return {
            "target_version": self.target_version,
            "state": self.state,
            "result_code": self.result_code,
            "started_at": _iso(self.started_at),
            "finished_at": _iso(self.finished_at),
        }


def _iso(value: Optional[datetime]) -> Optional[str]:
    return value.isoformat() if value is not None else None


def _now() -> datetime:
    return datetime.now(timezone.utc)


class UpdateAttemptStore(Protocol):
    async def latest(self, worker_id: str) -> Optional[UpdateAttempt]: ...

    async def latest_for(self, worker_id: str, target_version: str) -> Optional[UpdateAttempt]: ...

    async def open_attempt(self, worker_id: str, target_version: str, now: datetime) -> UpdateAttempt: ...

    async def finish(
        self, attempt_id: int, state: str, code: Optional[str], now: datetime
    ) -> Optional[UpdateAttempt]: ...

    async def insert_closed(
        self, worker_id: str, target_version: str, state: str, code: Optional[str], now: datetime
    ) -> UpdateAttempt: ...

    async def list_for(self, worker_id: str, limit: int = 10) -> list[UpdateAttempt]: ...

    async def latest_by_worker(self) -> dict[str, UpdateAttempt]: ...

    async def set_worker_state(self, worker_id: str, state: str) -> None: ...

    async def worker_versions(self) -> dict[str, Optional[str]]:
        """Agent_Version of every worker that is not revoked (``None`` when unknown)."""
        ...


class MemoryUpdateAttemptStore:
    """In-process store, for tests. ``versions`` plays the ``workers`` table (id -> Agent_Version)."""

    def __init__(self, versions: Optional[dict[str, Optional[str]]] = None) -> None:
        self.rows: list[UpdateAttempt] = []
        self.versions: dict[str, Optional[str]] = dict(versions or {})
        self.states: dict[str, str] = {}
        self._next = 1

    def _add(self, worker_id: str, target: str, state: str, code: Optional[str], now: datetime, closed: bool) -> UpdateAttempt:
        row = UpdateAttempt(self._next, worker_id, target, state, code, now, now if closed else None)
        self._next += 1
        self.rows.append(row)
        return row

    async def latest(self, worker_id: str) -> Optional[UpdateAttempt]:
        mine = [r for r in self.rows if r.worker_id == worker_id]
        return max(mine, key=lambda r: r.id) if mine else None

    async def latest_for(self, worker_id: str, target_version: str) -> Optional[UpdateAttempt]:
        mine = [r for r in self.rows if r.worker_id == worker_id and r.target_version == target_version]
        return max(mine, key=lambda r: r.id) if mine else None

    async def open_attempt(self, worker_id: str, target_version: str, now: datetime) -> UpdateAttempt:
        return self._add(worker_id, target_version, UPDATING, None, now, closed=False)

    async def finish(self, attempt_id: int, state: str, code: Optional[str], now: datetime) -> Optional[UpdateAttempt]:
        for index, row in enumerate(self.rows):
            if row.id == attempt_id and row.finished_at is None:
                done = UpdateAttempt(row.id, row.worker_id, row.target_version, state, code, row.started_at, now)
                self.rows[index] = done
                return done
        return None

    async def insert_closed(
        self, worker_id: str, target_version: str, state: str, code: Optional[str], now: datetime
    ) -> UpdateAttempt:
        return self._add(worker_id, target_version, state, code, now, closed=True)

    async def list_for(self, worker_id: str, limit: int = 10) -> list[UpdateAttempt]:
        return sorted((r for r in self.rows if r.worker_id == worker_id), key=lambda r: -r.id)[:limit]

    async def latest_by_worker(self) -> dict[str, UpdateAttempt]:
        latest: dict[str, UpdateAttempt] = {}
        for row in self.rows:
            if row.worker_id not in latest or row.id > latest[row.worker_id].id:
                latest[row.worker_id] = row
        return latest

    async def set_worker_state(self, worker_id: str, state: str) -> None:
        self.states[worker_id] = state

    async def worker_versions(self) -> dict[str, Optional[str]]:
        return dict(self.versions)


_COLUMNS = "id, worker_id, target_version, state, result_code, started_at, finished_at"


class PostgresUpdateAttemptStore:
    """``pleiades.update_attempts`` and ``workers.update_state`` through SQLAlchemy, run in a worker thread."""

    def __init__(self, database_url: str) -> None:
        from sqlalchemy import create_engine  # noqa: PLC0415

        from server.database import sqlalchemy_url  # noqa: PLC0415

        self._engine = create_engine(sqlalchemy_url(database_url), pool_pre_ping=True, pool_size=2, max_overflow=0)

    @staticmethod
    def _row(row: Any) -> UpdateAttempt:
        return UpdateAttempt(
            row.id, row.worker_id, row.target_version, row.state, row.result_code, row.started_at, row.finished_at
        )

    def _one(self, sql: str, params: dict[str, Any]) -> Optional[UpdateAttempt]:
        from sqlalchemy import text  # noqa: PLC0415

        with self._engine.begin() as conn:
            row = conn.execute(text(sql), params).first()
        return self._row(row) if row is not None else None

    def _many(self, sql: str, params: dict[str, Any]) -> list[UpdateAttempt]:
        from sqlalchemy import text  # noqa: PLC0415

        with self._engine.connect() as conn:
            return [self._row(r) for r in conn.execute(text(sql), params).all()]

    async def latest(self, worker_id: str) -> Optional[UpdateAttempt]:
        sql = (
            f'SELECT {_COLUMNS} FROM "pleiades"."update_attempts" WHERE worker_id = :w '
            "ORDER BY started_at DESC, id DESC LIMIT 1"
        )
        return await asyncio.to_thread(self._one, sql, {"w": worker_id})

    async def latest_for(self, worker_id: str, target_version: str) -> Optional[UpdateAttempt]:
        sql = (
            f'SELECT {_COLUMNS} FROM "pleiades"."update_attempts" WHERE worker_id = :w AND target_version = :t '
            "ORDER BY started_at DESC, id DESC LIMIT 1"
        )
        return await asyncio.to_thread(self._one, sql, {"w": worker_id, "t": target_version})

    async def open_attempt(self, worker_id: str, target_version: str, now: datetime) -> UpdateAttempt:
        sql = (
            'INSERT INTO "pleiades"."update_attempts" (worker_id, target_version, state, started_at) '
            f"VALUES (:w, :t, 'updating', :now) RETURNING {_COLUMNS}"
        )
        row = await asyncio.to_thread(self._one, sql, {"w": worker_id, "t": target_version, "now": now})
        assert row is not None
        return row

    async def finish(self, attempt_id: int, state: str, code: Optional[str], now: datetime) -> Optional[UpdateAttempt]:
        sql = (
            'UPDATE "pleiades"."update_attempts" SET state = :s, result_code = :c, finished_at = :now '
            f"WHERE id = :id AND finished_at IS NULL RETURNING {_COLUMNS}"
        )
        return await asyncio.to_thread(self._one, sql, {"s": state, "c": code, "now": now, "id": attempt_id})

    async def insert_closed(
        self, worker_id: str, target_version: str, state: str, code: Optional[str], now: datetime
    ) -> UpdateAttempt:
        sql = (
            'INSERT INTO "pleiades"."update_attempts" '
            "(worker_id, target_version, state, result_code, started_at, finished_at) "
            f"VALUES (:w, :t, :s, :c, :now, :now) RETURNING {_COLUMNS}"
        )
        row = await asyncio.to_thread(self._one, sql, {"w": worker_id, "t": target_version, "s": state, "c": code, "now": now})
        assert row is not None
        return row

    async def list_for(self, worker_id: str, limit: int = 10) -> list[UpdateAttempt]:
        sql = (
            f'SELECT {_COLUMNS} FROM "pleiades"."update_attempts" WHERE worker_id = :w '
            "ORDER BY started_at DESC, id DESC LIMIT :n"
        )
        return await asyncio.to_thread(self._many, sql, {"w": worker_id, "n": int(limit)})

    async def latest_by_worker(self) -> dict[str, UpdateAttempt]:
        sql = (
            f'SELECT DISTINCT ON (worker_id) {_COLUMNS} FROM "pleiades"."update_attempts" '
            "ORDER BY worker_id, started_at DESC, id DESC"
        )
        rows = await asyncio.to_thread(self._many, sql, {})
        return {r.worker_id: r for r in rows}

    async def set_worker_state(self, worker_id: str, state: str) -> None:
        await asyncio.to_thread(self._set_worker_state, worker_id, state)

    def _set_worker_state(self, worker_id: str, state: str) -> None:
        from sqlalchemy import text  # noqa: PLC0415

        with self._engine.begin() as conn:
            conn.execute(
                text('UPDATE "pleiades"."workers" SET update_state = :s WHERE id = :id'), {"s": state, "id": worker_id}
            )

    async def worker_versions(self) -> dict[str, Optional[str]]:
        return await asyncio.to_thread(self._worker_versions)

    def _worker_versions(self) -> dict[str, Optional[str]]:
        from sqlalchemy import text  # noqa: PLC0415

        with self._engine.connect() as conn:
            rows = conn.execute(
                text('SELECT id, agent_version FROM "pleiades"."workers" WHERE state <> \'revoked\' ORDER BY id')
            ).all()
        return {r.id: r.agent_version for r in rows}


# --- Bundle_Manifest version ------------------------------------------------------------------------


class BundleManifestVersion:
    """The ``version`` of ``manifest.json`` in the Worker_Bundles directory, re-read when the file changes.

    Callable: it returns the version text, or ``None`` when the manifest is missing or unreadable.
    """

    def __init__(self, bundles_dir: str | Path) -> None:
        self._path = Path(bundles_dir) / "manifest.json"
        self._stamp: Optional[tuple[int, int]] = None
        self._value: Optional[str] = None

    def __call__(self) -> Optional[str]:
        try:
            stat = self._path.stat()
            stamp = (stat.st_mtime_ns, stat.st_size)
            if stamp != self._stamp:
                version = json.loads(self._path.read_bytes()).get("version")
                self._value = version if isinstance(version, str) and version else None
                self._stamp = stamp
        except (OSError, ValueError, AttributeError):
            self._stamp, self._value = None, None
        return self._value


# --- service ----------------------------------------------------------------------------------------


class AgentUpdateService:
    """Records the update attempts of the workers and answers the Panel.

    ``manifest_version`` returns the current Bundle_Manifest version. ``fleet_enabled`` is the fleet Auto_Update
    setting. The hub calls ``on_update_status`` for each ``agent_update_status`` message and
    ``on_worker_connected`` after each accepted ``hello``.
    """

    def __init__(
        self,
        store: UpdateAttemptStore,
        manifest_version: Callable[[], Optional[str]],
        *,
        fleet_enabled: bool = True,
        audit: AuditSink = log_sink,
        clock: Callable[[], datetime] = _now,
    ) -> None:
        self.store = store
        self._manifest_version = manifest_version
        self.fleet_enabled = fleet_enabled
        self._audit = audit
        self._clock = clock

    def manifest_version(self) -> Optional[str]:
        return self._manifest_version()

    # -- the hub's side --

    async def on_update_status(self, worker_id: str, agent_version: Optional[str], status: proto.AgentUpdateStatus) -> None:
        """Store one ``agent_update_status`` message. A repeated final report of the same attempt changes nothing."""
        target = status.target_version or UNKNOWN_TARGET
        code = status.code or status.result
        now = self._clock()
        if status.state == UPDATING:
            existing = await self.store.latest_for(worker_id, target)
            if existing is None or not existing.open:
                await self.store.open_attempt(worker_id, target, now)
        else:
            await self._close(worker_id, agent_version, target, status.state, code, now)
        await self.refresh_state(worker_id, agent_version)

    async def on_worker_connected(self, worker_id: str, agent_version: Optional[str]) -> None:
        """A ``hello`` ends an attempt that was still ``updating``: the new build came back, or the old one did."""
        latest = await self.store.latest(worker_id)
        if latest is not None and latest.open and latest.state == UPDATING:
            if version_newer(latest.target_version, agent_version):
                await self._close(worker_id, agent_version, latest.target_version, ROLLED_BACK, CODE_NO_RECONNECT, self._clock())
            else:
                await self._close(worker_id, agent_version, latest.target_version, CURRENT, CODE_UPDATED, self._clock())
        await self.refresh_state(worker_id, agent_version)

    async def _close(
        self, worker_id: str, agent_version: Optional[str], target: str, state: str, code: Optional[str], now: datetime
    ) -> None:
        existing = await self.store.latest_for(worker_id, target)
        if existing is not None and not existing.open and existing.state == state:
            return  # the same final report again (the Gateway closed it on ``hello`` first, or a retry)
        if existing is not None and existing.open:
            await self.store.finish(existing.id, state, code, now)
        else:
            await self.store.insert_closed(worker_id, target, state, code, now)
        await self._record(worker_id, agent_version, target, state, code)

    async def _record(self, worker_id: str, agent_version: Optional[str], target: str, state: str, code: Optional[str]) -> None:
        """One system audit event for the end of an attempt. It holds versions and a code, nothing else."""
        details = {"target_version": target, "state": state, "agent_version": agent_version or "unknown"}
        if code:
            details["code"] = code
        try:
            await self._audit(
                AuditEvent("system", "worker.agent_update", worker_id, "", "success" if state == CURRENT else "failure", details)
            )
        except Exception:  # noqa: BLE001 - an audit failure must not undo an attempt record
            logger.exception("audit of an agent update failed")

    async def refresh_state(self, worker_id: str, agent_version: Optional[str]) -> str:
        """Compute the Update_State of one worker and store it in ``workers.update_state``."""
        latest = await self.store.latest(worker_id)
        state = update_state(
            agent_version,
            self._manifest_version(),
            self.fleet_enabled,
            ReportedUpdate(latest.state, latest.target_version) if latest is not None else None,
        )
        try:
            await self.store.set_worker_state(worker_id, state)
        except Exception:  # noqa: BLE001
            logger.exception("update state of worker %s could not be stored", worker_id)
        return state

    # -- the Panel's side --

    def _view(self, worker_id: str, agent_version: Optional[str], latest: Optional[UpdateAttempt], manifest: Optional[str]) -> dict[str, Any]:
        return {
            "worker_id": worker_id,
            "agent_version": agent_version,
            "update_state": update_state(
                agent_version, manifest, self.fleet_enabled,
                ReportedUpdate(latest.state, latest.target_version) if latest is not None else None,
            ),
            "outdated": is_outdated(agent_version, manifest),
            "last_attempt": latest.body() if latest is not None else None,
            "manifest_version": manifest,
        }  # fmt: skip

    async def summary(self, worker_id: str, agent_version: Optional[str]) -> dict[str, Any]:
        """The update fields of one worker (computed now, so a new manifest shows at once)."""
        return self._view(worker_id, agent_version, await self.store.latest(worker_id), self._manifest_version())

    async def summaries(self, workers: Optional[Iterable[tuple[str, Optional[str]]]] = None) -> dict[str, dict[str, Any]]:
        """The update fields of many workers by id; every non-revoked worker when ``workers`` is not given."""
        pairs = list(workers) if workers is not None else list((await self.store.worker_versions()).items())
        latest = await self.store.latest_by_worker()
        manifest = self._manifest_version()
        return {wid: self._view(wid, version, latest.get(wid), manifest) for wid, version in pairs}


__all__ = [
    "AgentUpdateService",
    "BundleManifestVersion",
    "MemoryUpdateAttemptStore",
    "PostgresUpdateAttemptStore",
    "ReportedUpdate",
    "UPDATE_STATES",
    "UpdateAttempt",
    "is_outdated",
    "parse_version",
    "update_allowed",
    "update_state",
    "version_newer",
]
