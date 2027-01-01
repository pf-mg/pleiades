"""Admin routes of the model picker and of the model push.

* ``GET /pleiades/admin/model-lookup`` and ``GET /pleiades/admin/curated-models``: the picker.
* ``POST .../workers/{worker_id}/model-push/preflight``: the Fit_Preview and the verdict, nothing is sent.
* ``POST .../workers/{worker_id}/model-push``: the push (the preflight runs again, it is authoritative).
* ``POST .../workers/{worker_id}/model-push/{operation_id}/cancel``: cancel an Active_Push.
* ``DELETE .../workers/{worker_id}/models/{model}``: remove an installed model.

All of them use the admin dependency of the Panel routes and are mounted on the admin router only. None is in
``WORKER_FILE_PATHS`` or under ``WORKER_PREFIX``, so ``route_class`` gives ``admin`` and the worker listener answers
404. A request never carries a registry host: the source of a download is the Gateway's Registry_Mirror setting.

Errors carry a language-neutral Error_Code from ``server.admin.error_codes`` as the code of the body
(``{"error": "<code>", "message": ..., "details": {...}}``); ``server.errors.ERROR_TABLE`` fixes its status.
"""

from __future__ import annotations

from typing import Any, Callable, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from pydantic import BaseModel, Field

from server.errors import ERROR_TABLE
from server.workers.curated_models import load_curated_list
from server.workers.model_push import ModelPushService, PushError, is_cloud_reference, parse_model_reference
from server.workers.model_registry import (
    MODEL_NOT_FOUND,
    REGISTRY_DISABLED,
    OverheadConfig,
    RegistryError,
    RegistryMetadata,
    RegistryReader,
    estimate_vram,
)

ROUTE_PREFIX = "/pleiades/admin"


def _error(code: str, message: str, **details: Any) -> HTTPException:
    """An error with an Error_Code. The status is the one of ``ERROR_TABLE``."""
    return HTTPException(ERROR_TABLE[code][0], detail={"code": code, "message": message, **details})


def _push_error(error: PushError) -> HTTPException:
    return _error(error.code, error.message, **{k: v for k, v in error.details.items() if v is not None})


class PushIn(BaseModel):
    """Body of a preflight or a push. ``override`` lists the Fit_Warning codes the Admin confirmed."""

    model: str = Field(min_length=1, max_length=300)
    override: list[str] = Field(default_factory=list, max_length=10)
    revision: Optional[str] = Field(default=None, max_length=64)  # Hugging Face commit id of a GGUF model


class ArtifactIn(BaseModel):
    """Body of the approval of a Hugging Face GGUF model: the reference and the commit id to use."""

    model: str = Field(min_length=1, max_length=300)
    revision: str = Field(min_length=1, max_length=64)


def lookup_body(reference: str, meta: RegistryMetadata, overhead: OverheadConfig) -> dict[str, Any]:
    """The answer of a lookup. ``vram`` is ``null`` when the metadata does not allow an estimate."""
    estimate = estimate_vram(meta, overhead)
    namespace_name, _, tag = reference.partition(":")
    return {
        "model": reference,
        "enabled": True,
        "tag": tag or "latest",
        "name": namespace_name,
        "download_bytes": meta.download_bytes,
        "parameter_billions": meta.parameter_billions,
        "quantization": meta.quantization,
        "downloadable": meta.downloadable,
        "cloud": is_cloud_reference(reference) or not meta.downloadable,
        "vram": None if estimate is None else {"gb": estimate.gb, "source": estimate.source},
    }


def build_router(
    reader: RegistryReader,
    overhead: Optional[OverheadConfig] = None,
    *,
    curated: Optional[Callable[[], list[str]]] = None,
    admin_dependency: Optional[Callable[..., Any]] = None,
    service: Optional[ModelPushService] = None,
) -> APIRouter:
    """``curated`` returns the Curated_List (default: read the data file at each request, so an edit needs no restart).

    The push routes exist only when ``service`` is given.
    """
    if admin_dependency is None:
        from server.auth.ip_allowlist import _default_admin_dependency  # noqa: PLC0415

        admin_dependency = _default_admin_dependency()
    config = overhead or OverheadConfig()
    read_curated = curated or load_curated_list
    router = APIRouter(prefix=ROUTE_PREFIX, tags=["pleiades"])

    def origin(request: Request) -> str:
        return request.client.host if request.client else ""

    @router.get("/model-lookup")
    async def model_lookup(
        model: str = Query(min_length=1, max_length=300), actor: str = Depends(admin_dependency)
    ) -> dict[str, Any]:
        reference = model.strip()
        if parse_model_reference(reference) is None:
            raise _error("invalid_model_reference", "The model reference is not valid.")
        result = await reader.lookup(reference)
        if isinstance(result, RegistryError):
            if result.code == REGISTRY_DISABLED:
                # Requirement 10.8: nothing is read, and every figure is unknown.
                return {
                    "model": reference,
                    "enabled": False,
                    "tag": None,
                    "download_bytes": None,
                    "parameter_billions": None,
                    "quantization": None,
                    "downloadable": None,
                    "cloud": is_cloud_reference(reference),
                    "vram": None,
                }
            if result.code == MODEL_NOT_FOUND:
                raise _error("model_not_found", "The registry does not know this model.")
            raise _error("registry_unreachable", "The registry could not be reached.")
        return lookup_body(reference, result, config)

    @router.get("/curated-models")
    async def curated_models(actor: str = Depends(admin_dependency)) -> dict[str, Any]:
        return {"models": list(read_curated())}

    if service is None:
        return router

    @router.post("/workers/{worker_id}/model-push/preflight")
    async def preflight(worker_id: str, body: PushIn, actor: str = Depends(admin_dependency)) -> dict[str, Any]:
        try:
            result = await service.preflight(worker_id, body.model.strip(), body.override, revision=body.revision)
        except PushError as error:
            raise _push_error(error) from None
        return result.body()

    @router.post("/workers/{worker_id}/model-push")
    async def push(
        worker_id: str, body: PushIn, request: Request, actor: str = Depends(admin_dependency)
    ) -> dict[str, Any]:
        try:
            outcome = await service.push(
                worker_id, body.model.strip(), body.override, actor=actor, origin_ip=origin(request), revision=body.revision
            )
        except PushError as error:
            raise _push_error(error) from None
        return {
            "status": outcome.status,
            "operation": None if outcome.operation is None else outcome.operation.body(),
        }

    @router.post("/model-artifacts")
    async def approve_artifact(body: ArtifactIn, actor: str = Depends(admin_dependency)) -> dict[str, Any]:
        """Resolve a Hugging Face GGUF model at a commit id and store its file, SHA-256 and size for the allocations."""
        try:
            artifact = await service.approve_artifact(body.model.strip(), body.revision.strip(), actor=actor)
        except PushError as error:
            raise _push_error(error) from None
        return {"model": body.model.strip(), "artifact": artifact.to_wire()}

    @router.post("/workers/{worker_id}/model-push/{operation_id}/cancel")
    async def cancel(
        worker_id: str, operation_id: int, request: Request, actor: str = Depends(admin_dependency)
    ) -> dict[str, Any]:
        try:
            operation = await service.cancel(worker_id, operation_id, actor=actor, origin_ip=origin(request))
        except PushError as error:
            raise _push_error(error) from None
        return {"operation": operation.body()}

    @router.delete("/workers/{worker_id}/models/{model:path}")
    async def remove(
        worker_id: str, model: str, request: Request, actor: str = Depends(admin_dependency)
    ) -> dict[str, Any]:
        try:
            outcome = await service.remove(worker_id, model.strip(), actor=actor, origin_ip=origin(request))
        except PushError as error:
            raise _push_error(error) from None
        return {
            "status": outcome.status,
            "operation": None if outcome.operation is None else outcome.operation.body(),
        }

    return router
