"""Synchronization of the models of a Backend_Instance (requirements 14.3, 14.4, 14.6, 14.7, 14.8; design: sync.py).

``BackendSync`` reads ``GET /models`` of an instance (``BackendClient.get_models``), keeps the published names
(``aliases.filter_published``: no deny-set alias, one name per served root) and reconciles them with the rows of
``pleiades.backend_models`` (``aliases.reconcile``):

* a new name is stored with its ``max_model_len`` and registered in the Catalog as ``pending_approval`` with that
  value as context size (``CatalogService.announce``, the same path a worker model takes);
* a name that is no longer listed is removed from ``backend_models``. When no other instance still lists it,
  ``on_removed`` is called so the owner of the Catalog can retire it;
* a name that stays is left alone, so an unchanged list changes nothing (idempotent).

Model names come only from the ``/models`` answer (requirement 14.8). When the instance cannot be read the stored
models stay as they are: a failed read is not evidence that a model disappeared.

``resync_on_not_found`` is for the dispatcher: a backend answered 404 for a published name, so the instance is
synchronized once at once, even when a synchronization is already running (the callers share that run).
``run_loop`` repeats the synchronization of every instance at ``PLEIADES_BACKEND_SYNC_SECONDS``.
"""
from __future__ import annotations

import asyncio
import logging
import os
from collections.abc import Awaitable, Callable, Iterable, Mapping
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Optional, Protocol

from server.backends.aliases import DEFAULT_ALIAS_DENY, filter_published, parse_deny_set, reconcile
from server.backends.client import BackendClient, BackendError
from server.backends.registry import BackendNotFound, BackendRegistry, InstanceRecord, SecretUnavailable

LOGGER = logging.getLogger(__name__)

DEFAULT_SYNC_SECONDS = 60.0
CATALOG_RUNTIME = "backend"
NOT_FOUND = 404

ClientFactory = Callable[[InstanceRecord, Optional[str]], BackendClient]


def sync_seconds(env: Optional[Mapping[str, str]] = None) -> float:
    """``PLEIADES_BACKEND_SYNC_SECONDS`` (a positive number), else the default."""
    env = os.environ if env is None else env
    raw = (env.get("PLEIADES_BACKEND_SYNC_SECONDS") or "").strip()
    try:
        value = float(raw)
    except ValueError:
        return DEFAULT_SYNC_SECONDS
    return value if value > 0 and value == value and value != float("inf") else DEFAULT_SYNC_SECONDS


def alias_deny(env: Optional[Mapping[str, str]] = None) -> tuple[str, ...]:
    """``PLEIADES_BACKEND_ALIAS_DENY`` (comma separated patterns), else the default deny set. Blank keeps the default,
    because the compose file passes an unset variable as an empty string."""
    env = os.environ if env is None else env
    raw = env.get("PLEIADES_BACKEND_ALIAS_DENY")
    return parse_deny_set(raw if raw is not None and raw.strip() else None)


def max_model_len_of(entry: Any) -> Optional[int]:
    """The positive integer ``max_model_len`` of a ``/models`` item, or None."""
    value = entry.get("max_model_len") if isinstance(entry, Mapping) else None
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else None


@dataclass(frozen=True)
class SyncResult:
    """The outcome of one synchronization. ``error`` is set (and nothing changed) when the read failed."""

    instance_id: str
    added: tuple[str, ...] = ()
    removed: tuple[str, ...] = ()
    kept: tuple[str, ...] = ()
    error: Optional[str] = None

    @property
    def ok(self) -> bool:
        return self.error is None


# --- store ----------------------------------------------------------------------------------------------------


class BackendModelStore(Protocol):
    """The rows of ``pleiades.backend_models``: the models an instance publishes."""

    async def list_models(self, instance_id: str) -> dict[str, Optional[int]]: ...
    async def upsert_model(self, instance_id: str, model: str, max_model_len: Optional[int]) -> None: ...
    async def delete_model(self, instance_id: str, model: str) -> bool: ...
    async def is_offered(self, model: str) -> bool: ...


class MemoryBackendModelStore:
    def __init__(self) -> None:
        self._rows: dict[tuple[str, str], tuple[Optional[int], datetime]] = {}

    async def list_models(self, instance_id: str) -> dict[str, Optional[int]]:
        return {m: v[0] for (i, m), v in self._rows.items() if i == instance_id}

    async def upsert_model(self, instance_id: str, model: str, max_model_len: Optional[int]) -> None:
        self._rows[(instance_id, model)] = (max_model_len, datetime.now(timezone.utc))

    async def delete_model(self, instance_id: str, model: str) -> bool:
        return self._rows.pop((instance_id, model), None) is not None

    async def is_offered(self, model: str) -> bool:
        return any(m == model for (_, m) in self._rows)


class PostgresBackendModelStore:
    """``pleiades.backend_models`` through SQLAlchemy, in a worker thread."""

    def __init__(self, database_url: str) -> None:
        from sqlalchemy import create_engine  # noqa: PLC0415

        from server.database import sqlalchemy_url  # noqa: PLC0415

        self._engine = create_engine(sqlalchemy_url(database_url), pool_pre_ping=True, pool_size=2, max_overflow=0)

    def dispose(self) -> None:
        self._engine.dispose()

    async def list_models(self, instance_id: str) -> dict[str, Optional[int]]:
        return await asyncio.to_thread(self._list, instance_id)

    def _list(self, instance_id: str) -> dict[str, Optional[int]]:
        from sqlalchemy import text  # noqa: PLC0415

        with self._engine.begin() as conn:
            rows = conn.execute(
                text('SELECT model, max_model_len FROM "pleiades"."backend_models" WHERE instance_id = CAST(:i AS uuid)'),
                {"i": instance_id},
            ).all()
        return {r[0]: r[1] for r in rows}

    async def upsert_model(self, instance_id: str, model: str, max_model_len: Optional[int]) -> None:
        await asyncio.to_thread(self._upsert, instance_id, model, max_model_len)

    def _upsert(self, instance_id: str, model: str, max_model_len: Optional[int]) -> None:
        from sqlalchemy import text  # noqa: PLC0415

        with self._engine.begin() as conn:
            conn.execute(
                text(
                    'INSERT INTO "pleiades"."backend_models" (instance_id, model, max_model_len) '
                    "VALUES (CAST(:i AS uuid), :m, :n) "
                    "ON CONFLICT (instance_id, model) DO UPDATE SET max_model_len = EXCLUDED.max_model_len, seen_at = now()"
                ),
                {"i": instance_id, "m": model, "n": max_model_len},
            )

    async def delete_model(self, instance_id: str, model: str) -> bool:
        return await asyncio.to_thread(self._delete, instance_id, model)

    def _delete(self, instance_id: str, model: str) -> bool:
        from sqlalchemy import text  # noqa: PLC0415

        with self._engine.begin() as conn:
            result = conn.execute(
                text('DELETE FROM "pleiades"."backend_models" WHERE instance_id = CAST(:i AS uuid) AND model = :m'),
                {"i": instance_id, "m": model},
            )
        return result.rowcount > 0

    async def is_offered(self, model: str) -> bool:
        return await asyncio.to_thread(self._is_offered, model)

    def _is_offered(self, model: str) -> bool:
        from sqlalchemy import text  # noqa: PLC0415

        with self._engine.begin() as conn:
            return conn.execute(
                text('SELECT 1 FROM "pleiades"."backend_models" WHERE model = :m LIMIT 1'), {"m": model}
            ).first() is not None


# --- service --------------------------------------------------------------------------------------------------


class BackendSync:
    """``catalog`` needs ``announce`` (a ``CatalogService``). ``client_factory`` builds the client of an instance
    from its record and its plaintext key; it exists for tests and defaults to ``BackendClient``."""

    def __init__(
        self,
        registry: BackendRegistry,
        models: BackendModelStore,
        catalog: Any,
        *,
        deny: Iterable[str] = DEFAULT_ALIAS_DENY,
        client_factory: Optional[ClientFactory] = None,
        on_removed: Optional[Callable[[str], Awaitable[None]]] = None,
    ) -> None:
        self._registry = registry
        self._models = models
        self._catalog = catalog
        self._deny = tuple(deny)
        self._client_factory = client_factory or (lambda inst, key: BackendClient(inst.base_url, key))
        self._on_removed = on_removed
        self._running: dict[str, asyncio.Task[SyncResult]] = {}

    async def sync_instance(self, instance_id: str) -> SyncResult:
        """Synchronize one instance now. A call that arrives while a run is under way shares its result."""
        task = self._running.get(instance_id)
        if task is None:
            task = asyncio.ensure_future(self._sync(instance_id))
            self._running[instance_id] = task
            task.add_done_callback(lambda _t, i=instance_id: self._running.pop(i, None))
        return await asyncio.shield(task)

    async def sync_all(self) -> list[SyncResult]:
        results: list[SyncResult] = []
        for instance in await self._registry.list_instances():
            results.append(await self.sync_instance(instance.id))
        return results

    async def resync_on_not_found(self, instance_id: str, error: BackendError) -> Optional[SyncResult]:
        """Synchronize at once when the backend answered 404. Any other error does nothing."""
        if error.status_code != NOT_FOUND:
            return None
        return await self.sync_instance(instance_id)

    async def run_loop(self, interval: Optional[float] = None, stop: Optional[asyncio.Event] = None) -> None:
        """Synchronize every instance each ``interval`` seconds until ``stop`` is set or the task is cancelled."""
        wait = sync_seconds() if interval is None else interval
        stop = stop or asyncio.Event()
        while not stop.is_set():
            try:
                await self.sync_all()
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001 - one bad round must not end the loop
                LOGGER.exception("backend model synchronization failed")
            try:
                await asyncio.wait_for(stop.wait(), timeout=wait)
            except asyncio.TimeoutError:
                pass

    async def _sync(self, instance_id: str) -> SyncResult:
        try:
            instance = await self._registry.get_instance(instance_id)
            key = await self._registry.get_api_key(instance_id)
        except BackendNotFound:
            return SyncResult(instance_id, error="instance not found")
        except SecretUnavailable as exc:
            return SyncResult(instance_id, error=str(exc))
        client = self._client_factory(instance, key)
        try:
            entries = await client.get_models()
        except BackendError as exc:
            LOGGER.warning("backend instance %s: /models failed (%s)", instance_id, exc)
            return SyncResult(instance_id, error=str(exc))
        finally:
            await client.aclose()
        stored = await self._models.list_models(instance_id)
        plan = reconcile(stored, entries, self._deny)
        lengths = {e["id"]: max_model_len_of(e) for e in entries if isinstance(e, Mapping) and isinstance(e.get("id"), str)}
        for name in plan.added:
            length = lengths.get(name)
            await self._models.upsert_model(instance_id, name, length)
            await self._catalog.announce(
                name,
                CATALOG_RUNTIME,
                context_window=length,
                capabilities={"ocr": True} if instance.kind == "ocr" else None,
                max_input_tokens=length,
            )
        for name in plan.kept:
            length = lengths.get(name)
            if length is not None and stored.get(name) != length:
                await self._models.upsert_model(instance_id, name, length)
        for name in plan.removed:
            await self._models.delete_model(instance_id, name)
            if self._on_removed is not None and not await self._models.is_offered(name):
                try:
                    await self._on_removed(name)
                except Exception:  # noqa: BLE001 - the offer is already updated
                    LOGGER.exception("retiring backend model %s failed", name)
        return SyncResult(instance_id, plan.added, plan.removed, plan.kept)


__all__ = [
    "BackendModelStore",
    "BackendSync",
    "MemoryBackendModelStore",
    "PostgresBackendModelStore",
    "SyncResult",
    "alias_deny",
    "filter_published",
    "max_model_len_of",
    "sync_seconds",
]
