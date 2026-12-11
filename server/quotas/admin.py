"""Administrator routes for the per-person quota limits (Requirements 13.2 and 17.1).

* ``GET    /pleiades/admin/quotas/{email}`` shows the override, the default and the effective limit of each window.
* ``PUT    /pleiades/admin/quotas/{email}`` sets the override. A window left ``null`` keeps the default.
* ``DELETE /pleiades/admin/quotas/{email}`` removes the override.

The routes are not in the client or worker route lists, so only the admin listener (port 4443) serves them, and
only to a gateway administrator. Each change is written to the audit log. The module does not import the gateway,
so it can be tested alone.
"""

from __future__ import annotations

from typing import Any, Callable, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from server.audit import AuditEvent, AuditSink, log_sink
from server.quotas.limits import Limits, OverrideStore, QuotaService, _checked, _key

ROUTE_PREFIX = "/pleiades/admin/quotas"
MAX_EMAIL = 254


class OverrideIn(BaseModel):
    """Limits in weighted tokens, by window name: ``5h``, ``week`` and ``month``."""

    limits: dict[str, Optional[float]] = Field(default_factory=dict)


def _person(raw: str) -> str:
    email = _key(raw)
    if not email or len(email) > MAX_EMAIL or any(c.isspace() for c in email):
        raise HTTPException(400, detail={"code": "invalid_request", "message": "Invalid e-mail address."})
    return email


def build_router(
    quota: QuotaService,
    overrides: OverrideStore,
    *,
    admin_dependency: Optional[Callable[..., Any]] = None,
    audit: AuditSink = log_sink,
) -> APIRouter:
    if admin_dependency is None:
        from server.auth.ip_allowlist import _default_admin_dependency  # noqa: PLC0415

        admin_dependency = _default_admin_dependency()
    router = APIRouter(prefix=ROUTE_PREFIX, tags=["pleiades"])

    def origin(request: Request) -> str:
        return request.client.host if request.client else ""

    @router.get("/{email}")
    async def show(email: str, actor: str = Depends(admin_dependency)) -> dict[str, Any]:
        person = _person(email)
        override = await overrides.get(person)
        return {
            "email": person,
            "override": override,
            "defaults": quota.defaults,
            "effective": await quota.limits_for(person),
        }

    @router.put("/{email}")
    async def set_override(
        email: str, body: OverrideIn, request: Request, actor: str = Depends(admin_dependency)
    ) -> dict[str, Any]:
        person = _person(email)
        try:
            limits: Limits = _checked(body.limits)
        except ValueError as exc:
            raise HTTPException(400, detail={"code": "invalid_request", "message": str(exc)}) from None
        await overrides.set(person, limits, actor)
        await audit(
            AuditEvent(
                actor,
                "quota.override_set",
                person,
                origin(request),
                "success",
                {"limit_5h": limits["5h"], "limit_week": limits["week"], "limit_month": limits["month"]},
            )
        )
        return {"email": person, "override": limits, "effective": await quota.limits_for(person)}

    @router.delete("/{email}")
    async def delete_override(email: str, request: Request, actor: str = Depends(admin_dependency)) -> dict[str, Any]:
        person = _person(email)
        if not await overrides.delete(person):
            raise HTTPException(404, detail={"code": "not_found", "message": "There is no override for this person."})
        await audit(AuditEvent(actor, "quota.override_deleted", person, origin(request), "success"))
        return {"email": person, "override": None, "effective": await quota.limits_for(person)}

    return router
