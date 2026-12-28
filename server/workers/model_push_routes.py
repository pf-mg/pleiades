"""Admin routes of the model picker: ``GET /pleiades/admin/model-lookup`` and ``GET /pleiades/admin/curated-models``.

Both are admin-only (the admin dependency of the Panel routes) and are mounted on the admin router only, so
the worker listener answers 404 for them. The routes of the push itself (preflight, push, cancel, remove) are
added to this module by the orchestration tasks.

Errors use the Panel convention: a generic ``code`` and the language-neutral Error_Code in ``reason``.
"""

from __future__ import annotations

from typing import Any, Callable, Optional

from fastapi import APIRouter, Depends, HTTPException, Query

from server.workers.curated_models import load_curated_list
from server.workers.model_push import is_cloud_reference, parse_model_reference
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


def _error(status: int, code: str, reason: str, message: str) -> HTTPException:
    return HTTPException(status, detail={"code": code, "message": message, "reason": reason})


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
) -> APIRouter:
    """``curated`` returns the Curated_List (default: read the data file at each request, so an edit needs no restart)."""
    if admin_dependency is None:
        from server.auth.ip_allowlist import _default_admin_dependency  # noqa: PLC0415

        admin_dependency = _default_admin_dependency()
    config = overhead or OverheadConfig()
    read_curated = curated or load_curated_list
    router = APIRouter(prefix=ROUTE_PREFIX, tags=["pleiades"])

    @router.get("/model-lookup")
    async def model_lookup(
        model: str = Query(min_length=1, max_length=300), actor: str = Depends(admin_dependency)
    ) -> dict[str, Any]:
        reference = model.strip()
        if parse_model_reference(reference) is None:
            raise _error(400, "invalid_request", "invalid_model_reference", "The model reference is not valid.")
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
                raise _error(404, "not_found", "model_not_found", "The registry does not know this model.")
            raise _error(503, "service_unavailable", "registry_unreachable", "The registry could not be reached.")
        return lookup_body(reference, result, config)

    @router.get("/curated-models")
    async def curated_models(actor: str = Depends(admin_dependency)) -> dict[str, Any]:
        return {"models": list(read_curated())}

    return router
