"""Administrator routes for the per-user quota limits.

* ``GET    /pleiades/admin/quotas/{user_id}`` shows the override, the default and the effective limit of each window.
* ``PUT    /pleiades/admin/quotas/{user_id}`` sets the override. A window left ``null`` keeps the default.
* ``DELETE /pleiades/admin/quotas/{user_id}`` removes the override.

The routes are not in the client or worker route lists, so only the admin listener (port 4443) serves them, and
only to a gateway administrator. Each change is written to the audit log. The module does not import the gateway,
so it can be tested alone.
"""

from __future__ import annotations

from typing import Any, Awaitable, Callable, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from server.audit import AuditEvent, AuditSink, log_sink
from server.auth.custom_auth import canonical_user_id
from server.quotas.limits import Limits, OverrideStore, QuotaService, _checked

ROUTE_PREFIX = "/pleiades/admin/quotas"


class OverrideIn(BaseModel):
    """Limits in weighted tokens, by window name: ``5h``, ``week`` and ``month``."""

    limits: dict[str, Optional[float]] = Field(default_factory=dict)


def _user_id(raw: str) -> str:
    """The canonical (lower-case, hyphenated) UUID in ``raw``, or a 400 ``invalid_request``."""
    user_id = canonical_user_id(raw)
    if user_id is None:
        raise HTTPException(400, detail={"code": "invalid_request", "message": "The user id must be a UUID."})
    return user_id

def build_router(
    quota: QuotaService,
    overrides: OverrideStore,
    *,
    admin_dependency: Optional[Callable[..., Any]] = None,
    audit: AuditSink = log_sink,
    detail: Optional[Callable[[str], Awaitable[Optional[dict[str, Any]]]]] = None,
) -> APIRouter:
    """`detail` adds the identity, windows, in-flight count, duplicates and audit events to the GET answer.

    It returns `None` for a user id the Gateway knows nothing about, which the route answers with 404 `not_found`.
    """
    if admin_dependency is None:
        from server.auth.ip_allowlist import _default_admin_dependency  # noqa: PLC0415

        admin_dependency = _default_admin_dependency()
    router = APIRouter(prefix=ROUTE_PREFIX, tags=["pleiades"])

    def origin(request: Request) -> str:
        return request.client.host if request.client else ""

    @router.get("/{user_id}")
    async def show(user_id: str, actor: str = Depends(admin_dependency)) -> dict[str, Any]:
        user_id = _user_id(user_id)
        extra: dict[str, Any] = {}
        if detail is not None:
            found = await detail(user_id)
            if found is None:
                raise HTTPException(404, detail={"code": "not_found", "message": "The Gateway does not know this user."})
            extra = found
        override = await overrides.get(user_id)
        return {
            "user_id": user_id,
            "override": override,
            "defaults": quota.defaults,
            "effective": await quota.limits_for(user_id),
            **extra,
        }

    @router.put("/{user_id}")
    async def set_override(
        user_id: str, body: OverrideIn, request: Request, actor: str = Depends(admin_dependency)
    ) -> dict[str, Any]:
        user_id = _user_id(user_id)
        try:
            limits: Limits = _checked(body.limits)
        except ValueError as exc:
            raise HTTPException(400, detail={"code": "invalid_request", "message": str(exc)}) from None
        await overrides.set(user_id, limits, actor)
        await audit(
            AuditEvent(
                actor,
                "quota.override_set",
                user_id,
                origin(request),
                "success",
                {"limit_5h": limits["5h"], "limit_week": limits["week"], "limit_month": limits["month"]},
            )
        )
        return {"user_id": user_id, "override": limits, "effective": await quota.limits_for(user_id)}

    @router.delete("/{user_id}")
    async def delete_override(user_id: str, request: Request, actor: str = Depends(admin_dependency)) -> dict[str, Any]:
        user_id = _user_id(user_id)
        if not await overrides.delete(user_id):
            raise HTTPException(404, detail={"code": "not_found", "message": "There is no override for this user."})
        await audit(AuditEvent(actor, "quota.override_deleted", user_id, origin(request), "success"))
        return {"user_id": user_id, "override": None, "effective": await quota.limits_for(user_id)}

    return router
