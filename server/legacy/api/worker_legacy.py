"""Legacy Worker routes kept during the Transition_Period.

Each route calls the same ``*_logic`` function as its new ``/worker/*``
counterpart, logs a warning naming the new route and answers with
``Deprecation: true``.
"""

import logging

from typing import Callable

from fastapi import APIRouter, Depends, HTTPException, Request, Response
from fastapi.exception_handlers import request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from sqlalchemy.orm import Session

from server.legacy.auth import AuthContext, require_worker
from server.legacy.database import get_db
from server.workers import worker as worker_api

logger = logging.getLogger("pleiades.server.worker.legacy")

class LegacyRoute(APIRoute):
    """Adds ``Deprecation: true`` to error responses too.

    ``HTTPException`` and validation errors drop headers set on the injected
    ``Response``, so they are re-raised/rebuilt here with the header.
    """

    def get_route_handler(self) -> Callable:
        original = super().get_route_handler()

        async def handler(request: Request) -> Response:
            try:
                return await original(request)
            except HTTPException as exc:
                headers = {**(exc.headers or {}), "Deprecation": "true"}
                raise HTTPException(status_code=exc.status_code, detail=exc.detail, headers=headers) from exc
            except RequestValidationError as exc:
                res = await request_validation_exception_handler(request, exc)
                res.headers["Deprecation"] = "true"
                return res

        return handler


router = APIRouter(tags=["worker-legacy"], deprecated=True, route_class=LegacyRoute)


def mark_deprecated(response: Response, old: str, new: str) -> None:
    response.headers["Deprecation"] = "true"
    logger.warning("Legacy route %s used; migrate to %s", old, new)


@router.post("/register")
def register(payload: dict, response: Response, ctx: AuthContext = Depends(require_worker), db: Session = Depends(get_db)):
    mark_deprecated(response, "/register", "/worker/register")
    return worker_api.register_logic(db, payload)


@router.post("/heartbeat")
def heartbeat(payload: dict, response: Response, ctx: AuthContext = Depends(require_worker), db: Session = Depends(get_db)):
    mark_deprecated(response, "/heartbeat", "/worker/heartbeat")
    return worker_api.heartbeat_logic(db, payload)


@router.post("/jobs/{job_id}/result")
def job_result(job_id: str, payload: dict, response: Response, ctx: AuthContext = Depends(require_worker), db: Session = Depends(get_db)):
    mark_deprecated(response, "/jobs/{job_id}/result", "/worker/jobs/{job_id}/result")
    return worker_api.job_result_logic(db, job_id, payload)


@router.get("/node/server-model-policy")
def server_policy(response: Response, ctx: AuthContext = Depends(require_worker), db: Session = Depends(get_db)):
    mark_deprecated(response, "/node/server-model-policy", "/worker/server-model-policy")
    return worker_api.server_policy_logic(db)


@router.post("/node/console-key")
def console_key(payload: dict, response: Response, ctx: AuthContext = Depends(require_worker), db: Session = Depends(get_db)):
    mark_deprecated(response, "/node/console-key", "/worker/console-key")
    return worker_api.console_key_logic(db, payload)
