"""Personal workers: the GPU of one user.

* ``POST /v1/pleiades/workers/registration-code`` (client port): a person with a valid key gets a one-time
  registration code that makes the worker personal. The code carries the ``user_id`` of the token, so the worker
  starts ``private`` with that account as its owner. The person is never read from the body. The e-mail stored
  with the owner is only a label, read from the identity store.
* ``POST /pleiades/worker/sharing`` (worker port, Worker_Token): the owner switches the worker between
  ``private`` (serves only the owner) and ``shared`` (serves the cluster too).
* ``GET /pleiades/worker/allocation`` and ``POST /pleiades/worker/allocation/accept`` (worker port): the owner
  sees and accepts an allocation an administrator requested. Until then it stays ``pending_owner`` and the
  worker does not receive it.

Pause, resume and unregister need no new route: the worker CLI pauses and resumes through the ``ready``
message of the connection, and ``POST /pleiades/worker/unregister`` already answers to the Worker_Token alone.

The module does not import the gateway, so it can be tested alone.
"""

from __future__ import annotations

import asyncio
import json
import logging
from typing import Any, Awaitable, Callable, Literal, Optional

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from server.audit import AuditEvent, AuditSink, log_sink
from server.governance.allocation import (
    ACTIVE,
    OWNER,
    PENDING_OWNER,
    AllocationNotAllowed,
    AllocationRefused,
    AllocationService,
    UnknownWorker,
    WorkerHardware,
)
from server.governance.fit import AllocationItem, FitService
from server.identity.records import IdentityStore
from server.quotas.reservations import canonical_user_id
from server.workers.registry import (
    DEFAULT_CODE_TTL_SECONDS,
    MAX_CODE_TTL_SECONDS,
    MIN_CODE_TTL_SECONDS,
    WorkerIdentity,
    WorkerRegistry,
    worker_dependency,
)

logger = logging.getLogger(__name__)

CODE_PATH = "/v1/pleiades/workers/registration-code"
Authenticate = Callable[[Any, str], Awaitable[Any]]


class PersonalCodeMiddleware:
    """Answers ``POST /v1/pleiades/workers/registration-code`` for the person the key names.

    Authentication is the one of the client listener (``authenticate(request, api_key)``), so a personal key and
    the service key with the identity headers both work. The owner is the ``user_id`` of the token, never the
    e-mail. The optional JSON body is ``{"ttl_seconds": int}``.
    """

    def __init__(
        self,
        app: Any,
        registry: WorkerRegistry,
        authenticate: Authenticate,
        audit: AuditSink = log_sink,
        identities: Optional[IdentityStore] = None,
    ) -> None:
        self.app = app
        self.registry = registry
        self.authenticate = authenticate
        self.audit = audit
        self.identities = identities

    async def _label(self, user_id: str, token: Any) -> Optional[str]:
        """E-mail shown with the owner: the identity store record, else the label the token carries."""
        if self.identities is not None:
            try:
                record = await asyncio.to_thread(self.identities.get, user_id)
            except Exception:  # noqa: BLE001 - a label is not worth failing the request
                logger.exception("identity record of the owner could not be read")
                record = None
            if record is not None and record.email:
                return record.email
        return getattr(token, "user_email", None) or None

    async def __call__(self, scope: dict, receive: Callable, send: Callable) -> None:
        if scope["type"] != "http" or scope.get("method") != "POST" or scope.get("path") != CODE_PATH:
            await self.app(scope, receive, send)
            return
        from starlette.requests import Request as StarletteRequest  # noqa: PLC0415
        from starlette.responses import JSONResponse  # noqa: PLC0415

        from server.auth.key_status import AuthError  # noqa: PLC0415
        from server.errors import error_response  # noqa: PLC0415

        request = StarletteRequest(scope, receive)
        try:
            key = request.headers.get("authorization") or request.headers.get("x-api-key") or ""
            token = await self.authenticate(request, key)
            # The owner is the account (``user_id``). A token without a valid one gets no code: no e-mail fallback.
            try:
                user_id = canonical_user_id(getattr(token, "user_id", None) or "")
            except ValueError:
                raise AuthError("invalid_token") from None
            ttl = await self._ttl(request)
            if ttl is None:
                response: Any = error_response(
                    "invalid_request",
                    f"ttl_seconds must be an integer from {MIN_CODE_TTL_SECONDS} to {MAX_CODE_TTL_SECONDS}.",
                    chat=False,
                )
            else:
                issued = await self.registry.create_code(
                    user_id, owner_user_id=user_id, owner_email=await self._label(user_id, token), ttl_seconds=ttl
                )
                origin = request.client.host if request.client else ""
                await self.audit(
                    AuditEvent(
                        user_id,
                        "registration_code.create_personal",
                        "-",
                        origin,
                        "success",
                        {"ttl_seconds": ttl},
                    )
                )
                response = JSONResponse(
                    {
                        "code": issued.code,
                        "expires_at": issued.expires_at.isoformat(),
                        "owner_user_id": issued.owner_user_id,
                        "owner_email": issued.owner_email,
                    },
                    status_code=201,
                    headers={"cache-control": "no-store"},
                )
        except AuthError as error:
            response = error_response(error.code, error.message, chat=False)
        except Exception:  # noqa: BLE001
            logger.exception("personal registration code failed")
            response = error_response("internal_error", "Internal server error.", chat=False)
        await response(scope, receive, send)

    @staticmethod
    async def _ttl(request: Any) -> Optional[int]:
        """The requested lifetime, the default for an empty body, or ``None`` for an invalid one."""
        raw = await request.body()
        if not raw.strip():
            return DEFAULT_CODE_TTL_SECONDS
        try:
            value = json.loads(raw)
        except ValueError:
            return None
        if not isinstance(value, dict):
            return None
        ttl = value.get("ttl_seconds", DEFAULT_CODE_TTL_SECONDS)
        if isinstance(ttl, bool) or not isinstance(ttl, int) or not MIN_CODE_TTL_SECONDS <= ttl <= MAX_CODE_TTL_SECONDS:
            return None
        return ttl


class SharingIn(BaseModel):
    sharing: Literal["private", "shared"]


class AllocationBody(BaseModel):
    models: list[str] = Field(default_factory=list, max_length=100)


DEFAULT_RUNTIME = "ollama"


def _forbidden() -> HTTPException:
    return HTTPException(
        403, detail={"code": "forbidden", "message": "Only the owner of a personal worker can do this."}
    )


def build_router(
    registry: WorkerRegistry,
    allocations: Optional[AllocationService] = None,
    *,
    audit: AuditSink = log_sink,
    on_change: Optional[Callable[[], Awaitable[Any]]] = None,
    fit: Optional[FitService] = None,
) -> APIRouter:
    """Worker-port routes of the owner. ``on_change`` runs after the sharing mode changes (catalog sync)."""
    require_worker = worker_dependency(registry)
    router = APIRouter(tags=["pleiades"])

    def origin(request: Request) -> str:
        return request.client.host if request.client else ""

    def owner_of(worker: WorkerIdentity) -> str:
        """The User_Id of the owner. A worker without ``owner_user_id`` has no owner."""
        if not worker.owner_user_id:
            raise _forbidden()
        return worker.owner_user_id

    @router.post("/pleiades/worker/sharing")
    async def set_sharing(
        body: SharingIn, request: Request, worker: WorkerIdentity = Depends(require_worker)
    ) -> dict[str, Any]:
        owner = owner_of(worker)
        if not await registry.set_sharing(worker, body.sharing):
            raise _forbidden()
        await audit(
            AuditEvent(owner, "worker.sharing", worker.id, origin(request), "success", {"sharing": body.sharing})
        )
        if on_change is not None:
            try:
                await on_change()
            except Exception:  # noqa: BLE001 - the mode is stored; the catalog catches up on its next sync
                logger.exception("catalog sync after a sharing change failed")
        return {"worker_id": worker.id, "sharing": body.sharing}

    if allocations is not None:

        @router.get("/pleiades/worker/allocation")
        async def show_allocation(worker: WorkerIdentity = Depends(require_worker)) -> dict[str, Any]:
            owner_of(worker)
            rows = await allocations.list_for(worker.id)
            fit_rows = await fit.list_for(worker.id) if fit is not None else []
            return {
                "worker_id": worker.id,
                "active": [a.model for a in rows if a.state == ACTIVE],
                "pending": [{"model": a.model, "requested_by": a.requested_by} for a in rows if a.state == PENDING_OWNER],
                "fit": [
                    {
                        "model": f.model,
                        "status": f.status,
                        "required_gb": f.required_gb,
                        "usable_gb": f.usable_gb,
                        "residency": f.residency,
                        "reason": f.reason,
                    }
                    for f in fit_rows
                ],
            }

        @router.put("/pleiades/worker/allocation")
        async def set_allocation(
            body: AllocationBody, request: Request, worker: WorkerIdentity = Depends(require_worker)
        ) -> dict[str, Any]:
            owner = owner_of(worker)
            names = sorted({m.strip() for m in body.models if m.strip()})
            runtimes: dict[str, str] = {}
            if fit is not None:
                for row in await fit.list_for(worker.id):
                    runtimes.setdefault(row.model, row.runtime)
            items = [AllocationItem(m, runtimes.get(m, DEFAULT_RUNTIME)) for m in names]
            try:
                policy = await allocations.policy(WorkerHardware(worker.id, owner_email=worker.owner_email or owner), names, OWNER)
                rows = await allocations.set_allocation(
                    worker.id, items, actor=owner, actor_kind=OWNER, origin_ip=origin(request)
                )
            except UnknownWorker:
                raise HTTPException(404, detail={"code": "not_found", "message": "Worker not found."}) from None
            except AllocationNotAllowed as exc:
                raise HTTPException(
                    409,
                    detail={
                        "code": "conflict",
                        "message": "The Catalog does not allow these models.",
                        "reason": "model_not_allowed",
                        "refusals": [
                            {"code": r.code, "model": r.model, "state": r.state, "reason": r.reason}
                            for r in exc.result.refusals
                        ],
                    },
                ) from None
            except AllocationRefused as exc:
                check = exc.check
                raise HTTPException(
                    409,
                    detail={
                        "code": "conflict",
                        "message": "The models do not fit in the VRAM of this worker.",
                        "reason": "allocation_refused",
                        "required_gb": check.required_gb,
                        "available_gb": check.available_gb,
                        "unknown_models": list(check.unknown),
                    },
                ) from None
            return {
                "worker_id": worker.id,
                "allocations": [{"model": a.model, "state": a.state} for a in rows],
                "model_requests": list(policy.requests),
            }

        @router.post("/pleiades/worker/allocation/accept")
        async def accept_allocation(request: Request, worker: WorkerIdentity = Depends(require_worker)) -> dict[str, Any]:
            owner = owner_of(worker)
            accepted = await allocations.accept(worker.id, actor=owner, origin_ip=origin(request))
            return {"worker_id": worker.id, "accepted": [a.model for a in accepted]}

    return router
