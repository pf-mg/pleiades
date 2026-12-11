from dataclasses import dataclass
from fastapi import Depends, Header, HTTPException
from sqlalchemy.orm import Session
from server.legacy.api_keys import verify_api_key
from server.legacy.config import get_settings
from server.legacy.database import get_db
from server.legacy.models_orm import ApiKey, Application, now
from server.legacy.worker_console import normalize_application_type


@dataclass
class AuthContext:
    credential_type: str
    scopes: set[str]
    application_id: str | None = None
    owner_id: str | None = None
    system_id: str | None = None
    api_key_id: str | None = None
    application_type: str | None = None
    linked_worker_id: str | None = None

    @property
    def linked_node_id(self) -> str | None:  # legacy name (transition period)
        return self.linked_worker_id


def _bearer(authorization: str | None) -> str:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail={"error": "unauthorized"})
    return authorization.split(" ", 1)[1]


def authenticate(authorization: str | None = Header(None), db: Session = Depends(get_db)) -> AuthContext:
    settings = get_settings()
    if not settings.auth_enabled:
        return AuthContext("admin", {"admin:applications", "admin:keys", "admin:workers", "admin:nodes", "admin:jobs", "admin:models"})
    token = _bearer(authorization)
    if token == settings.admin_api_key:
        return AuthContext("admin", {"admin:applications", "admin:keys", "admin:workers", "admin:nodes", "admin:jobs", "admin:models"})
    if token == settings.worker_token:
        return AuthContext("worker", {"worker:register", "worker:heartbeat", "worker:result"})
    for key in db.query(ApiKey).filter(ApiKey.status == "active").all():
        if verify_api_key(token, key.key_hash):
            app = db.get(Application, key.application_id)
            if not app or not app.is_active:
                break
            key.last_used_at = now()
            db.commit()
            return AuthContext(
                "application",
                set(filter(None, key.scopes.split(","))),
                app.application_id,
                app.owner_id,
                app.system_id,
                key.key_id,
                normalize_application_type(app.application_type),
                app.linked_node_id,
            )
    raise HTTPException(status_code=401, detail={"error": "unauthorized"})


def require_admin(ctx: AuthContext = Depends(authenticate)) -> AuthContext:
    if ctx.credential_type == "admin" or "admin:applications" in ctx.scopes:
        return ctx
    raise HTTPException(status_code=403, detail={"error": "forbidden"})


def require_worker(ctx: AuthContext = Depends(authenticate)) -> AuthContext:
    if ctx.credential_type == "worker":
        return ctx
    raise HTTPException(status_code=403, detail={"error": "invalid_credential_type"})


def require_application(scope: str):
    def dep(ctx: AuthContext = Depends(authenticate)) -> AuthContext:
        if ctx.credential_type == "worker":
            raise HTTPException(
                status_code=403,
                detail={
                    "error": "invalid_credential_type",
                    "message": "Worker Token does not authorize inference calls. Use an Application API Key.",
                },
            )
        if ctx.credential_type == "admin":
            return ctx
        if ctx.credential_type == "application" and scope in ctx.scopes:
            return ctx
        raise HTTPException(status_code=403, detail={"error": "forbidden"})
    return dep


# Transition alias for the pre-rename name.
require_node = require_worker
