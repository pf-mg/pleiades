"""Registry of External_Backends and their Backend_Instances (requirements 14.1, 14.2, 14.9; design: registry.py).

``BackendRegistry`` holds the rules and the store holds the rows (``pleiades.external_backends`` and
``pleiades.backend_instances``, migration 0020).

The API key of an instance is sealed with the gateway's existing encrypted-secret helper
(``litellm.proxy.common_utils.encrypt_decrypt_utils``: ``encrypt_value_helper`` and ``decrypt_value_helper``, keyed by
``LITELLM_SALT_KEY``) and stored in ``api_key_enc``. The key never appears in a record, an error message or a log
line: records carry only ``has_api_key``. ``get_api_key`` is the single read path and is meant for the client that
sends the ``x-api-key`` header.
"""
from __future__ import annotations

import asyncio
import uuid
from dataclasses import dataclass, field, replace
from datetime import datetime, timezone
from typing import Any, Callable, Optional, Protocol
from urllib.parse import urlsplit

KINDS: frozenset[str] = frozenset({"chat", "ocr", "speech"})
AVAILABLE = "available"
UNAVAILABLE = "unavailable"
MAX_NAME_LENGTH = 100
MAX_ERROR_LENGTH = 500
_UNSET: Any = object()


class BackendRegistryError(Exception):
    """Base class of the registry errors. Messages never contain an API key."""


class InvalidBackend(BackendRegistryError):
    """The name, kind, base URL or concurrency limit is not acceptable."""


class DuplicateBackend(BackendRegistryError):
    """A backend with this name exists."""


class BackendNotFound(BackendRegistryError):
    """No backend or instance has this id."""


class SecretUnavailable(BackendRegistryError):
    """The API key could not be sealed or opened (for example the salt key is missing or changed)."""


@dataclass(frozen=True)
class BackendRecord:
    id: str
    name: str
    created_by: str
    created_at: datetime


@dataclass(frozen=True)
class InstanceRecord:
    """An instance without its key: ``has_api_key`` says whether one is stored."""

    id: str
    backend_id: str
    kind: str
    base_url: str
    concurrency_limit: int
    has_api_key: bool
    state: str = AVAILABLE
    last_probe_at: Optional[datetime] = None
    last_error: Optional[str] = None

    @property
    def insecure_channel(self) -> bool:
        """True while the base URL uses ``http`` (requirement 14.11)."""
        return self.base_url.lower().startswith("http://")


@dataclass
class _InstanceRow:
    record: InstanceRecord
    api_key_enc: Optional[bytes] = field(default=None, repr=False)


class BackendStore(Protocol):
    async def add_backend(self, name: str, created_by: str) -> BackendRecord: ...
    async def get_backend(self, backend_id: str) -> Optional[BackendRecord]: ...
    async def list_backends(self) -> list[BackendRecord]: ...
    async def delete_backend(self, backend_id: str) -> bool: ...
    async def add_instance(
        self, backend_id: str, kind: str, base_url: str, concurrency_limit: int, api_key_enc: Optional[bytes]
    ) -> InstanceRecord: ...
    async def get_instance(self, instance_id: str) -> Optional[InstanceRecord]: ...
    async def list_instances(self, backend_id: Optional[str] = None) -> list[InstanceRecord]: ...
    async def update_instance(
        self,
        instance_id: str,
        base_url: Optional[str] = None,
        concurrency_limit: Optional[int] = None,
        api_key_enc: Any = _UNSET,
    ) -> Optional[InstanceRecord]: ...
    async def delete_instance(self, instance_id: str) -> bool: ...
    async def get_api_key_enc(self, instance_id: str) -> Optional[bytes]: ...
    async def set_probe(
        self, instance_id: str, state: str, error: Optional[str], at: datetime
    ) -> Optional[InstanceRecord]: ...


# --- sealing --------------------------------------------------------------------------------------------------


def seal_api_key(api_key: str) -> bytes:
    """Encrypt with the gateway helper. Raises ``SecretUnavailable`` without echoing the value."""
    try:
        from litellm.proxy.common_utils.encrypt_decrypt_utils import encrypt_value_helper  # noqa: PLC0415

        sealed = encrypt_value_helper(api_key)
    except Exception as exc:  # noqa: BLE001 - the helper raises several types; none may carry the key out
        raise SecretUnavailable(f"the API key could not be encrypted ({type(exc).__name__})") from None
    if not isinstance(sealed, str) or not sealed or sealed == api_key:
        raise SecretUnavailable("the API key could not be encrypted")
    return sealed.encode("utf-8")


def open_api_key(sealed: bytes) -> str:
    """Decrypt with the gateway helper. Raises ``SecretUnavailable`` when the stored value cannot be read."""
    try:
        from litellm.proxy.common_utils.encrypt_decrypt_utils import decrypt_value_helper  # noqa: PLC0415

        value = decrypt_value_helper(bytes(sealed).decode("utf-8"), key="backend_instance_api_key", exception_type="debug")
    except Exception as exc:  # noqa: BLE001
        raise SecretUnavailable(f"the stored API key could not be decrypted ({type(exc).__name__})") from None
    if not isinstance(value, str) or not value:
        raise SecretUnavailable("the stored API key could not be decrypted")
    return value


# --- validation -----------------------------------------------------------------------------------------------


def _clean_name(name: object) -> str:
    value = name.strip() if isinstance(name, str) else ""
    if not value or len(value) > MAX_NAME_LENGTH or any(ord(c) < 32 for c in value):
        raise InvalidBackend(f"name must be 1 to {MAX_NAME_LENGTH} printable characters")
    return value


def _clean_kind(kind: object) -> str:
    if not isinstance(kind, str) or kind not in KINDS:
        raise InvalidBackend("kind must be chat, ocr or speech")
    return kind


def _clean_url(base_url: object) -> str:
    value = base_url.strip() if isinstance(base_url, str) else ""
    try:
        parts = urlsplit(value)
        host = parts.hostname
        parts.port  # noqa: B018 - raises ValueError for a bad port
    except ValueError:
        raise InvalidBackend("base_url is not a valid URL") from None
    if parts.scheme not in ("http", "https") or not host:
        raise InvalidBackend("base_url must be an http or https URL with a host")
    if parts.username or parts.password:
        raise InvalidBackend("base_url must not carry credentials; use the API key field")
    if parts.query or parts.fragment:
        raise InvalidBackend("base_url must not carry a query or a fragment")
    return value.rstrip("/")


def _clean_limit(limit: object) -> int:
    if isinstance(limit, bool) or not isinstance(limit, int) or limit <= 0:
        raise InvalidBackend("concurrency_limit must be a positive integer")
    return limit


def _clean_key(api_key: object) -> Optional[str]:
    """None or empty means no key. A non-empty key is kept as given, without surrounding whitespace."""
    if api_key is None:
        return None
    if not isinstance(api_key, str):
        raise InvalidBackend("api_key must be a string")
    value = api_key.strip()
    return value or None


# --- registry -------------------------------------------------------------------------------------------------


class BackendRegistry:
    def __init__(
        self,
        store: BackendStore,
        seal: Callable[[str], bytes] = seal_api_key,
        open_: Callable[[bytes], str] = open_api_key,
    ) -> None:
        self._store = store
        self._seal = seal
        self._open = open_

    async def create_backend(self, name: str, created_by: str) -> BackendRecord:
        return await self._store.add_backend(_clean_name(name), created_by)

    async def get_backend(self, backend_id: str) -> BackendRecord:
        found = await self._store.get_backend(backend_id)
        if found is None:
            raise BackendNotFound("backend not found")
        return found

    async def list_backends(self) -> list[BackendRecord]:
        return await self._store.list_backends()

    async def delete_backend(self, backend_id: str) -> None:
        """Removes the backend; its instances and their models go with it (cascade)."""
        if not await self._store.delete_backend(backend_id):
            raise BackendNotFound("backend not found")

    async def add_instance(
        self,
        backend_id: str,
        kind: str,
        base_url: str,
        concurrency_limit: int,
        api_key: Optional[str] = None,
    ) -> InstanceRecord:
        kind, base_url, limit, key = _clean_kind(kind), _clean_url(base_url), _clean_limit(concurrency_limit), _clean_key(api_key)
        await self.get_backend(backend_id)
        sealed = self._seal(key) if key is not None else None
        return await self._store.add_instance(backend_id, kind, base_url, limit, sealed)

    async def get_instance(self, instance_id: str) -> InstanceRecord:
        found = await self._store.get_instance(instance_id)
        if found is None:
            raise BackendNotFound("instance not found")
        return found

    async def list_instances(self, backend_id: Optional[str] = None) -> list[InstanceRecord]:
        return await self._store.list_instances(backend_id)

    async def update_instance(
        self,
        instance_id: str,
        base_url: Optional[str] = None,
        concurrency_limit: Optional[int] = None,
        api_key: Any = _UNSET,
    ) -> InstanceRecord:
        """Changes the given fields. ``api_key`` left out keeps the stored key; ``None`` or ``""`` removes it."""
        url = _clean_url(base_url) if base_url is not None else None
        limit = _clean_limit(concurrency_limit) if concurrency_limit is not None else None
        sealed: Any = _UNSET
        if api_key is not _UNSET:
            key = _clean_key(api_key)
            sealed = self._seal(key) if key is not None else None
        updated = await self._store.update_instance(instance_id, url, limit, sealed)
        if updated is None:
            raise BackendNotFound("instance not found")
        return updated

    async def delete_instance(self, instance_id: str) -> None:
        if not await self._store.delete_instance(instance_id):
            raise BackendNotFound("instance not found")

    async def get_api_key(self, instance_id: str) -> Optional[str]:
        """The plaintext key for the outgoing ``x-api-key`` header, or None when the instance has none.

        Call it only to build the request. Do not log, return or store the result."""
        await self.get_instance(instance_id)
        sealed = await self._store.get_api_key_enc(instance_id)
        return None if sealed is None else self._open(sealed)

    async def record_probe(self, instance_id: str, ok: bool, error: Optional[str] = None) -> InstanceRecord:
        """Stores the outcome of a probe: the state and the last error (truncated, absent when ``ok``)."""
        text = None if ok else (error or "probe failed")[:MAX_ERROR_LENGTH]
        updated = await self._store.set_probe(instance_id, AVAILABLE if ok else UNAVAILABLE, text, datetime.now(timezone.utc))
        if updated is None:
            raise BackendNotFound("instance not found")
        return updated


# --- stores ---------------------------------------------------------------------------------------------------


class MemoryBackendStore:
    """In-memory store for tests and for the tools that need no database."""

    def __init__(self) -> None:
        self._backends: dict[str, BackendRecord] = {}
        self._instances: dict[str, _InstanceRow] = {}

    async def add_backend(self, name: str, created_by: str) -> BackendRecord:
        if any(b.name == name for b in self._backends.values()):
            raise DuplicateBackend("a backend with this name exists")
        record = BackendRecord(str(uuid.uuid4()), name, created_by, datetime.now(timezone.utc))
        self._backends[record.id] = record
        return record

    async def get_backend(self, backend_id: str) -> Optional[BackendRecord]:
        return self._backends.get(backend_id)

    async def list_backends(self) -> list[BackendRecord]:
        return sorted(self._backends.values(), key=lambda b: (b.created_at, b.name))

    async def delete_backend(self, backend_id: str) -> bool:
        if self._backends.pop(backend_id, None) is None:
            return False
        for iid in [i for i, row in self._instances.items() if row.record.backend_id == backend_id]:
            del self._instances[iid]
        return True

    async def add_instance(
        self, backend_id: str, kind: str, base_url: str, concurrency_limit: int, api_key_enc: Optional[bytes]
    ) -> InstanceRecord:
        record = InstanceRecord(str(uuid.uuid4()), backend_id, kind, base_url, concurrency_limit, api_key_enc is not None)
        self._instances[record.id] = _InstanceRow(record, api_key_enc)
        return record

    async def get_instance(self, instance_id: str) -> Optional[InstanceRecord]:
        row = self._instances.get(instance_id)
        return row.record if row else None

    async def list_instances(self, backend_id: Optional[str] = None) -> list[InstanceRecord]:
        rows = [r.record for r in self._instances.values() if backend_id is None or r.record.backend_id == backend_id]
        return sorted(rows, key=lambda r: (r.base_url, r.id))

    async def update_instance(
        self,
        instance_id: str,
        base_url: Optional[str] = None,
        concurrency_limit: Optional[int] = None,
        api_key_enc: Any = _UNSET,
    ) -> Optional[InstanceRecord]:
        row = self._instances.get(instance_id)
        if row is None:
            return None
        changes: dict[str, Any] = {}
        if base_url is not None:
            changes["base_url"] = base_url
        if concurrency_limit is not None:
            changes["concurrency_limit"] = concurrency_limit
        if api_key_enc is not _UNSET:
            row.api_key_enc = api_key_enc
            changes["has_api_key"] = api_key_enc is not None
        row.record = replace(row.record, **changes)
        return row.record

    async def delete_instance(self, instance_id: str) -> bool:
        return self._instances.pop(instance_id, None) is not None

    async def get_api_key_enc(self, instance_id: str) -> Optional[bytes]:
        row = self._instances.get(instance_id)
        return row.api_key_enc if row else None

    async def set_probe(
        self, instance_id: str, state: str, error: Optional[str], at: datetime
    ) -> Optional[InstanceRecord]:
        row = self._instances.get(instance_id)
        if row is None:
            return None
        row.record = replace(row.record, state=state, last_error=error, last_probe_at=at)
        return row.record


_INSTANCE_COLUMNS = (
    "id::text AS id, backend_id::text AS backend_id, kind, base_url, concurrency_limit, "
    "(api_key_enc IS NOT NULL) AS has_api_key, state, last_probe_at, last_error"
)


def _instance(row: Any) -> InstanceRecord:
    return InstanceRecord(
        id=row["id"],
        backend_id=row["backend_id"],
        kind=row["kind"],
        base_url=row["base_url"],
        concurrency_limit=row["concurrency_limit"],
        has_api_key=bool(row["has_api_key"]),
        state=row["state"],
        last_probe_at=row["last_probe_at"],
        last_error=row["last_error"],
    )


def _backend(row: Any) -> BackendRecord:
    return BackendRecord(row["id"], row["name"], row["created_by"], row["created_at"])


class PostgresBackendStore:
    """``pleiades.external_backends`` and ``pleiades.backend_instances`` through SQLAlchemy, in a worker thread."""

    def __init__(self, database_url: str) -> None:
        from sqlalchemy import create_engine  # noqa: PLC0415

        from server.database import sqlalchemy_url  # noqa: PLC0415

        self._engine = create_engine(sqlalchemy_url(database_url), pool_pre_ping=True, pool_size=2, max_overflow=0)

    def dispose(self) -> None:
        self._engine.dispose()

    async def add_backend(self, name: str, created_by: str) -> BackendRecord:
        return await asyncio.to_thread(self._add_backend, name, created_by)

    def _add_backend(self, name: str, created_by: str) -> BackendRecord:
        from sqlalchemy import text  # noqa: PLC0415
        from sqlalchemy.exc import IntegrityError  # noqa: PLC0415

        try:
            with self._engine.begin() as conn:
                row = conn.execute(
                    text(
                        'INSERT INTO "pleiades"."external_backends" (name, created_by) VALUES (:n, :by) '
                        "RETURNING id::text AS id, name, created_by, created_at"
                    ),
                    {"n": name, "by": created_by},
                ).mappings().one()
        except IntegrityError:
            raise DuplicateBackend("a backend with this name exists") from None
        return _backend(row)

    async def get_backend(self, backend_id: str) -> Optional[BackendRecord]:
        return await asyncio.to_thread(self._get_backend, backend_id)

    def _get_backend(self, backend_id: str) -> Optional[BackendRecord]:
        from sqlalchemy import text  # noqa: PLC0415

        if not _is_uuid(backend_id):
            return None
        with self._engine.begin() as conn:
            row = conn.execute(
                text(
                    'SELECT id::text AS id, name, created_by, created_at FROM "pleiades"."external_backends" '
                    "WHERE id = CAST(:id AS uuid)"
                ),
                {"id": backend_id},
            ).mappings().first()
        return _backend(row) if row else None

    async def list_backends(self) -> list[BackendRecord]:
        return await asyncio.to_thread(self._list_backends)

    def _list_backends(self) -> list[BackendRecord]:
        from sqlalchemy import text  # noqa: PLC0415

        with self._engine.begin() as conn:
            rows = conn.execute(
                text(
                    'SELECT id::text AS id, name, created_by, created_at FROM "pleiades"."external_backends" '
                    "ORDER BY created_at, name"
                )
            ).mappings().all()
        return [_backend(r) for r in rows]

    async def delete_backend(self, backend_id: str) -> bool:
        return await asyncio.to_thread(self._delete, "external_backends", backend_id)

    async def add_instance(
        self, backend_id: str, kind: str, base_url: str, concurrency_limit: int, api_key_enc: Optional[bytes]
    ) -> InstanceRecord:
        return await asyncio.to_thread(self._add_instance, backend_id, kind, base_url, concurrency_limit, api_key_enc)

    def _add_instance(
        self, backend_id: str, kind: str, base_url: str, concurrency_limit: int, api_key_enc: Optional[bytes]
    ) -> InstanceRecord:
        from sqlalchemy import text  # noqa: PLC0415

        with self._engine.begin() as conn:
            row = conn.execute(
                text(
                    'INSERT INTO "pleiades"."backend_instances" '
                    "(backend_id, kind, base_url, api_key_enc, concurrency_limit) "
                    "VALUES (CAST(:b AS uuid), :k, :u, :key, :c) RETURNING " + _INSTANCE_COLUMNS
                ),
                {"b": backend_id, "k": kind, "u": base_url, "key": api_key_enc, "c": concurrency_limit},
            ).mappings().one()
        return _instance(row)

    async def get_instance(self, instance_id: str) -> Optional[InstanceRecord]:
        return await asyncio.to_thread(self._get_instance, instance_id)

    def _get_instance(self, instance_id: str) -> Optional[InstanceRecord]:
        from sqlalchemy import text  # noqa: PLC0415

        if not _is_uuid(instance_id):
            return None
        with self._engine.begin() as conn:
            row = conn.execute(
                text('SELECT ' + _INSTANCE_COLUMNS + ' FROM "pleiades"."backend_instances" WHERE id = CAST(:id AS uuid)'),
                {"id": instance_id},
            ).mappings().first()
        return _instance(row) if row else None

    async def list_instances(self, backend_id: Optional[str] = None) -> list[InstanceRecord]:
        return await asyncio.to_thread(self._list_instances, backend_id)

    def _list_instances(self, backend_id: Optional[str]) -> list[InstanceRecord]:
        from sqlalchemy import text  # noqa: PLC0415

        if backend_id is not None and not _is_uuid(backend_id):
            return []
        with self._engine.begin() as conn:
            rows = conn.execute(
                text(
                    'SELECT ' + _INSTANCE_COLUMNS + ' FROM "pleiades"."backend_instances" '
                    "WHERE (CAST(:b AS uuid) IS NULL OR backend_id = CAST(:b AS uuid)) ORDER BY base_url, id"
                ),
                {"b": backend_id},
            ).mappings().all()
        return [_instance(r) for r in rows]

    async def update_instance(
        self,
        instance_id: str,
        base_url: Optional[str] = None,
        concurrency_limit: Optional[int] = None,
        api_key_enc: Any = _UNSET,
    ) -> Optional[InstanceRecord]:
        return await asyncio.to_thread(self._update_instance, instance_id, base_url, concurrency_limit, api_key_enc)

    def _update_instance(
        self, instance_id: str, base_url: Optional[str], concurrency_limit: Optional[int], api_key_enc: Any
    ) -> Optional[InstanceRecord]:
        from sqlalchemy import text  # noqa: PLC0415

        if not _is_uuid(instance_id):
            return None
        sets, params = [], {"id": instance_id}
        if base_url is not None:
            sets.append("base_url = :u")
            params["u"] = base_url
        if concurrency_limit is not None:
            sets.append("concurrency_limit = :c")
            params["c"] = concurrency_limit
        if api_key_enc is not _UNSET:
            sets.append("api_key_enc = :key")
            params["key"] = api_key_enc
        if not sets:
            return self._get_instance(instance_id)
        with self._engine.begin() as conn:
            row = conn.execute(
                text(
                    'UPDATE "pleiades"."backend_instances" SET ' + ", ".join(sets)
                    + " WHERE id = CAST(:id AS uuid) RETURNING " + _INSTANCE_COLUMNS
                ),
                params,
            ).mappings().first()
        return _instance(row) if row else None

    async def delete_instance(self, instance_id: str) -> bool:
        return await asyncio.to_thread(self._delete, "backend_instances", instance_id)

    def _delete(self, table: str, row_id: str) -> bool:
        from sqlalchemy import text  # noqa: PLC0415

        if table not in ("external_backends", "backend_instances") or not _is_uuid(row_id):
            return False
        with self._engine.begin() as conn:
            result = conn.execute(text(f'DELETE FROM "pleiades"."{table}" WHERE id = CAST(:id AS uuid)'), {"id": row_id})
        return result.rowcount > 0

    async def get_api_key_enc(self, instance_id: str) -> Optional[bytes]:
        return await asyncio.to_thread(self._get_api_key_enc, instance_id)

    def _get_api_key_enc(self, instance_id: str) -> Optional[bytes]:
        from sqlalchemy import text  # noqa: PLC0415

        if not _is_uuid(instance_id):
            return None
        with self._engine.begin() as conn:
            value = conn.execute(
                text('SELECT api_key_enc FROM "pleiades"."backend_instances" WHERE id = CAST(:id AS uuid)'),
                {"id": instance_id},
            ).scalar()
        return None if value is None else bytes(value)

    async def set_probe(
        self, instance_id: str, state: str, error: Optional[str], at: datetime
    ) -> Optional[InstanceRecord]:
        return await asyncio.to_thread(self._set_probe, instance_id, state, error, at)

    def _set_probe(self, instance_id: str, state: str, error: Optional[str], at: datetime) -> Optional[InstanceRecord]:
        from sqlalchemy import text  # noqa: PLC0415

        if not _is_uuid(instance_id):
            return None
        with self._engine.begin() as conn:
            row = conn.execute(
                text(
                    'UPDATE "pleiades"."backend_instances" SET state = :s, last_error = :e, last_probe_at = :at '
                    "WHERE id = CAST(:id AS uuid) RETURNING " + _INSTANCE_COLUMNS
                ),
                {"s": state, "e": error, "at": at, "id": instance_id},
            ).mappings().first()
        return _instance(row) if row else None


def _is_uuid(value: object) -> bool:
    try:
        uuid.UUID(str(value))
    except ValueError:
        return False
    return True
