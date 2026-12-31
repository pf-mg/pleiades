"""Admin routes of the External_Backends (requirements 14.1 to 14.3, 14.7, 14.9, 14.11; design: Admin API and panel).

* ``GET /pleiades/admin/backends``: every backend with its instances, their probe state and their models.
* ``POST /pleiades/admin/backends`` and ``DELETE /pleiades/admin/backends/{backend_id}``.
* ``POST /pleiades/admin/backends/{backend_id}/instances`` registers an instance and reads its ``/models`` at once.
* ``GET``, ``PUT`` and ``DELETE /pleiades/admin/backends/{backend_id}/instances/{instance_id}``. ``GET`` is the probe
  state: the stored state, the last probe time and error, the breaker and the requests in flight.
* ``POST .../instances/{instance_id}/sync`` reads ``/models`` now and records the outcome as a probe.
* ``PUT .../instances/{instance_id}/models`` approves, blocks or otherwise changes the catalog state of a model the
  instance lists. The catalog service audits that change.

The API key is accepted on create and update and never returned: a view carries only ``has_api_key``. An instance whose
base URL uses ``http`` carries ``insecure_channel`` so the Panel can warn about the unencrypted channel. A change of the
URL or the key calls ``dispatcher.invalidate(instance_id)`` so the next request opens a client with the new values.
Every change is audited; an audit record holds no key. The module does not import the gateway.
"""
from __future__ import annotations

import logging
from datetime import datetime
from typing import Any, Mapping, Optional, Protocol

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from server.audit import AuditEvent, AuditSink, log_sink
from server.backends.registry import (
    _UNSET,
    BackendNotFound,
    BackendRecord,
    BackendRegistry,
    BackendRegistryError,
    DuplicateBackend,
    InstanceRecord,
    InvalidBackend,
    SecretUnavailable,
)
from server.backends.sync import BackendModelStore, BackendSync, SyncResult
from server.errors import ERROR_TABLE
from server.governance.catalog import InvalidCatalogInput, ModelState, UnknownModel, VramRequired

logger = logging.getLogger(__name__)

ADMIN_ROUTE_PREFIX = "/pleiades/admin/backends"
ACTION_CREATED = "backend.created"
ACTION_DELETED = "backend.deleted"
ACTION_INSTANCE_ADDED = "backend.instance_added"
ACTION_INSTANCE_UPDATED = "backend.instance_updated"
ACTION_INSTANCE_DELETED = "backend.instance_deleted"
ACTION_INSTANCE_SYNCED = "backend.instance_synced"
MAX_KEY_LENGTH = 4096
MAX_URL_LENGTH = 2048
MAX_CONCURRENCY = 10_000


class DispatcherLike(Protocol):
    async def invalidate(self, instance_id: str) -> None: ...
    def in_flight(self, instance_id: str) -> int: ...
    def available(self, instance_id: str) -> bool: ...


class CatalogLike(Protocol):
    async def get(self, model: str) -> Any: ...
    async def set_state(self, model: str, state: ModelState, *, actor: str, reason: Optional[str] = None, origin_ip: str = "") -> Any: ...


class RouteError(Exception):
    def __init__(self, code: str, message: str) -> None:
        super().__init__(code)
        self.code = code
        self.message = message


def _error_of(error: BackendRegistryError) -> RouteError:
    if isinstance(error, BackendNotFound):
        return RouteError("not_found", str(error))
    if isinstance(error, DuplicateBackend):
        return RouteError("conflict", str(error))
    if isinstance(error, SecretUnavailable):
        return RouteError("service_unavailable", str(error))
    if isinstance(error, InvalidBackend):
        return RouteError("invalid_request", str(error))
    return RouteError("internal_error", "The backend registry failed.")


def _iso(value: Optional[datetime]) -> Optional[str]:
    return value.isoformat() if value is not None else None


def _sync_body(result: SyncResult) -> dict[str, Any]:
    return {"added": list(result.added), "removed": list(result.removed), "kept": len(result.kept), "error": result.error}


class BackendAdminService:
    def __init__(
        self,
        registry: BackendRegistry,
        models: BackendModelStore,
        sync: BackendSync,
        catalog: CatalogLike,
        dispatcher: Optional[DispatcherLike] = None,
        *,
        audit: AuditSink = log_sink,
    ) -> None:
        self._registry = registry
        self._models = models
        self._sync = sync
        self._catalog = catalog
        self._dispatcher = dispatcher
        self._audit = audit

    async def _record(self, action: str, target: str, actor: str, origin_ip: str, details: Mapping[str, Any]) -> None:
        try:
            await self._audit(AuditEvent(actor, action, target, origin_ip, "success", dict(details)))
        except Exception:  # noqa: BLE001 - an audit failure must not undo a stored change
            logger.exception("audit of %s failed", action)

    async def _invalidate(self, instance_id: str) -> None:
        if self._dispatcher is None:
            return
        try:
            await self._dispatcher.invalidate(instance_id)
        except Exception:  # noqa: BLE001 - the next request still checks the stored URL
            logger.exception("backend instance %s could not be invalidated", instance_id)

    async def _instance_of(self, backend_id: str, instance_id: str) -> InstanceRecord:
        try:
            record = await self._registry.get_instance(instance_id)
        except BackendRegistryError as error:
            raise _error_of(error) from None
        if record.backend_id != backend_id:
            raise RouteError("not_found", "instance not found")
        return record

    async def _instance_view(self, record: InstanceRecord) -> dict[str, Any]:
        entries = await self._models.list_models(record.id)
        models = []
        for name in sorted(entries):
            entry = await self._catalog.get(name)
            models.append(
                {
                    "model": name,
                    "max_model_len": entries[name],
                    "state": entry.state.value if entry is not None else None,
                    "reason": entry.reason if entry is not None else None,
                }
            )
        dispatcher = self._dispatcher
        return {
            "id": record.id,
            "backend_id": record.backend_id,
            "kind": record.kind,
            "base_url": record.base_url,
            "concurrency_limit": record.concurrency_limit,
            "has_api_key": record.has_api_key,
            "insecure_channel": record.insecure_channel,
            "state": record.state,
            "last_probe_at": _iso(record.last_probe_at),
            "last_error": record.last_error,
            "in_flight": dispatcher.in_flight(record.id) if dispatcher is not None else 0,
            "breaker_open": dispatcher is not None and not dispatcher.available(record.id),
            "models": models,
        }

    async def _backend_view(self, backend: BackendRecord, instances: list[InstanceRecord]) -> dict[str, Any]:
        return {
            "id": backend.id,
            "name": backend.name,
            "created_by": backend.created_by,
            "created_at": _iso(backend.created_at),
            "instances": [await self._instance_view(i) for i in instances if i.backend_id == backend.id],
        }

    async def _synced(self, record: InstanceRecord) -> SyncResult:
        result = await self._sync.sync_instance(record.id)
        try:
            await self._registry.record_probe(record.id, result.ok, result.error)
        except BackendRegistryError:
            pass
        return result

    async def list_backends(self) -> dict[str, Any]:
        instances = await self._registry.list_instances()
        return {"backends": [await self._backend_view(b, instances) for b in await self._registry.list_backends()]}

    async def create_backend(self, name: str, *, actor: str, origin_ip: str = "") -> dict[str, Any]:
        try:
            backend = await self._registry.create_backend(name, actor)
        except BackendRegistryError as error:
            raise _error_of(error) from None
        await self._record(ACTION_CREATED, backend.id, actor, origin_ip, {"name": backend.name})
        return await self._backend_view(backend, [])

    async def delete_backend(self, backend_id: str, *, actor: str, origin_ip: str = "") -> dict[str, Any]:
        try:
            backend = await self._registry.get_backend(backend_id)
            instances = await self._registry.list_instances(backend_id)
            await self._registry.delete_backend(backend_id)
        except BackendRegistryError as error:
            raise _error_of(error) from None
        for instance in instances:
            await self._invalidate(instance.id)
        await self._record(ACTION_DELETED, backend.id, actor, origin_ip, {"name": backend.name, "instances": len(instances)})
        return {"deleted": True}

    async def add_instance(
        self,
        backend_id: str,
        kind: str,
        base_url: str,
        concurrency_limit: int,
        api_key: Optional[str],
        *,
        actor: str,
        origin_ip: str = "",
    ) -> dict[str, Any]:
        try:
            record = await self._registry.add_instance(backend_id, kind, base_url, concurrency_limit, api_key)
        except BackendRegistryError as error:
            raise _error_of(error) from None
        details = {
            "backend_id": backend_id,
            "kind": record.kind,
            "base_url": record.base_url,
            "concurrency_limit": record.concurrency_limit,
            "has_api_key": record.has_api_key,
            "insecure_channel": record.insecure_channel,
        }
        await self._record(ACTION_INSTANCE_ADDED, record.id, actor, origin_ip, details)
        result = await self._synced(record)
        return {"instance": await self._instance_view(await self._registry.get_instance(record.id)), "sync": _sync_body(result)}

    async def show_instance(self, backend_id: str, instance_id: str) -> dict[str, Any]:
        return await self._instance_view(await self._instance_of(backend_id, instance_id))

    async def update_instance(
        self,
        backend_id: str,
        instance_id: str,
        *,
        base_url: Optional[str],
        concurrency_limit: Optional[int],
        api_key: Any = _UNSET,
        actor: str,
        origin_ip: str = "",
    ) -> dict[str, Any]:
        before = await self._instance_of(backend_id, instance_id)
        try:
            after = await self._registry.update_instance(instance_id, base_url, concurrency_limit, api_key)
        except BackendRegistryError as error:
            raise _error_of(error) from None
        key_changed = api_key is not _UNSET
        url_changed = after.base_url != before.base_url
        changed = [
            name
            for name, did in (
                ("base_url", url_changed),
                ("concurrency_limit", after.concurrency_limit != before.concurrency_limit),
                ("api_key", key_changed),
            )
            if did
        ]
        if url_changed or key_changed:
            await self._invalidate(instance_id)
        details = {
            "changed": changed,
            "base_url": after.base_url,
            "concurrency_limit": after.concurrency_limit,
            "has_api_key": after.has_api_key,
            "insecure_channel": after.insecure_channel,
        }
        await self._record(ACTION_INSTANCE_UPDATED, instance_id, actor, origin_ip, details)
        result = await self._synced(after) if url_changed or key_changed else None
        view = await self._instance_view(await self._registry.get_instance(instance_id))
        return {"instance": view, "sync": _sync_body(result) if result is not None else None}

    async def delete_instance(self, backend_id: str, instance_id: str, *, actor: str, origin_ip: str = "") -> dict[str, Any]:
        record = await self._instance_of(backend_id, instance_id)
        try:
            await self._registry.delete_instance(instance_id)
        except BackendRegistryError as error:
            raise _error_of(error) from None
        await self._invalidate(instance_id)
        await self._record(ACTION_INSTANCE_DELETED, instance_id, actor, origin_ip, {"backend_id": backend_id, "base_url": record.base_url})
        return {"deleted": True}

    async def sync_instance(self, backend_id: str, instance_id: str, *, actor: str, origin_ip: str = "") -> dict[str, Any]:
        record = await self._instance_of(backend_id, instance_id)
        result = await self._synced(record)
        if result.ok and record.state != "available":
            await self._invalidate(instance_id)
        details = {"ok": result.ok, "added": list(result.added), "removed": list(result.removed)}
        await self._record(ACTION_INSTANCE_SYNCED, instance_id, actor, origin_ip, details)
        view = await self._instance_view(await self._registry.get_instance(instance_id))
        return {"instance": view, "sync": _sync_body(result)}

    async def set_model_state(
        self,
        backend_id: str,
        instance_id: str,
        model: str,
        state: str,
        reason: Optional[str],
        *,
        actor: str,
        origin_ip: str = "",
    ) -> dict[str, Any]:
        await self._instance_of(backend_id, instance_id)
        if model not in await self._models.list_models(instance_id):
            raise RouteError("not_found", "The instance does not list this model.")
        try:
            target = ModelState(state)
        except ValueError:
            raise RouteError("invalid_request", "Unknown model state.") from None
        try:
            entry = await self._catalog.set_state(model, target, actor=actor, reason=reason, origin_ip=origin_ip)
        except UnknownModel:
            raise RouteError("not_found", "Model not found.") from None
        except VramRequired as error:
            raise RouteError(error.code, str(error)) from None
        except InvalidCatalogInput as error:
            raise RouteError("invalid_request", str(error)) from None
        return {"model": entry.model, "state": entry.state.value, "reason": entry.reason}


class BackendIn(BaseModel):
    name: str = Field(min_length=1, max_length=200)


class InstanceIn(BaseModel):
    kind: str = Field(min_length=1, max_length=20)
    base_url: str = Field(min_length=1, max_length=MAX_URL_LENGTH)
    concurrency_limit: int = Field(ge=1, le=MAX_CONCURRENCY)
    api_key: Optional[str] = Field(default=None, max_length=MAX_KEY_LENGTH)


class InstanceUpdateIn(BaseModel):
    base_url: Optional[str] = Field(default=None, min_length=1, max_length=MAX_URL_LENGTH)
    concurrency_limit: Optional[int] = Field(default=None, ge=1, le=MAX_CONCURRENCY)
    api_key: Optional[str] = Field(default=None, max_length=MAX_KEY_LENGTH)


class ModelStateIn(BaseModel):
    model: str = Field(min_length=1, max_length=256)
    state: str = Field(min_length=1, max_length=40)
    reason: Optional[str] = Field(default=None, max_length=500)


def _http(error: RouteError) -> HTTPException:
    return HTTPException(ERROR_TABLE[error.code][0], detail={"code": error.code, "message": error.message})


def _origin(request: Request) -> str:
    return request.client.host if request.client else ""


def build_admin_router(service: BackendAdminService, *, admin_dependency: Optional[Any] = None) -> APIRouter:
    if admin_dependency is None:
        from server.auth.ip_allowlist import _default_admin_dependency  # noqa: PLC0415

        admin_dependency = _default_admin_dependency()
    admin = admin_dependency
    router = APIRouter(tags=["pleiades"])
    instance_path = f"{ADMIN_ROUTE_PREFIX}/{{backend_id}}/instances/{{instance_id}}"

    @router.get(ADMIN_ROUTE_PREFIX)
    async def list_backends(actor: str = Depends(admin)) -> dict[str, Any]:
        return await service.list_backends()

    @router.post(ADMIN_ROUTE_PREFIX, status_code=201)
    async def create_backend(body: BackendIn, request: Request, actor: str = Depends(admin)) -> dict[str, Any]:
        try:
            return await service.create_backend(body.name, actor=actor, origin_ip=_origin(request))
        except RouteError as error:
            raise _http(error) from None

    @router.delete(f"{ADMIN_ROUTE_PREFIX}/{{backend_id}}")
    async def delete_backend(backend_id: str, request: Request, actor: str = Depends(admin)) -> dict[str, Any]:
        try:
            return await service.delete_backend(backend_id, actor=actor, origin_ip=_origin(request))
        except RouteError as error:
            raise _http(error) from None

    @router.post(f"{ADMIN_ROUTE_PREFIX}/{{backend_id}}/instances", status_code=201)
    async def add_instance(backend_id: str, body: InstanceIn, request: Request, actor: str = Depends(admin)) -> dict[str, Any]:
        try:
            return await service.add_instance(
                backend_id, body.kind, body.base_url, body.concurrency_limit, body.api_key, actor=actor, origin_ip=_origin(request)
            )
        except RouteError as error:
            raise _http(error) from None

    @router.get(instance_path)
    async def show_instance(backend_id: str, instance_id: str, actor: str = Depends(admin)) -> dict[str, Any]:
        try:
            return await service.show_instance(backend_id, instance_id)
        except RouteError as error:
            raise _http(error) from None

    @router.put(instance_path)
    async def update_instance(
        backend_id: str, instance_id: str, body: InstanceUpdateIn, request: Request, actor: str = Depends(admin)
    ) -> dict[str, Any]:
        try:
            return await service.update_instance(
                backend_id,
                instance_id,
                base_url=body.base_url,
                concurrency_limit=body.concurrency_limit,
                api_key=body.api_key if "api_key" in body.model_fields_set else _UNSET,
                actor=actor,
                origin_ip=_origin(request),
            )
        except RouteError as error:
            raise _http(error) from None

    @router.delete(instance_path)
    async def delete_instance(backend_id: str, instance_id: str, request: Request, actor: str = Depends(admin)) -> dict[str, Any]:
        try:
            return await service.delete_instance(backend_id, instance_id, actor=actor, origin_ip=_origin(request))
        except RouteError as error:
            raise _http(error) from None

    @router.post(f"{instance_path}/sync")
    async def sync_instance(backend_id: str, instance_id: str, request: Request, actor: str = Depends(admin)) -> dict[str, Any]:
        try:
            return await service.sync_instance(backend_id, instance_id, actor=actor, origin_ip=_origin(request))
        except RouteError as error:
            raise _http(error) from None

    @router.put(f"{instance_path}/models")
    async def set_model_state(
        backend_id: str, instance_id: str, body: ModelStateIn, request: Request, actor: str = Depends(admin)
    ) -> dict[str, Any]:
        try:
            return await service.set_model_state(
                backend_id, instance_id, body.model, body.state, body.reason, actor=actor, origin_ip=_origin(request)
            )
        except RouteError as error:
            raise _http(error) from None

    return router


__all__ = ["BackendAdminService", "build_admin_router"]
