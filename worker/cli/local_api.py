from fastapi import APIRouter, Header, HTTPException
from .executor import WorkerExecutor


def build_router(shared_secret: str | None, executor: WorkerExecutor, secret_loader=None) -> APIRouter:
    router = APIRouter()

    @router.get("/health")
    def health():
        return {"ok": True, "component": "pleiades-worker"}

    @router.post("/local/execute")
    def execute(payload: dict, authorization: str | None = Header(None)):
        current_secret = secret_loader() if secret_loader else shared_secret
        if authorization != f"Bearer {current_secret}":
            raise HTTPException(401, detail={"error": "unauthorized"})
        return executor.execute(payload["model"], payload.get("messages", []), payload.get("timeout_seconds", 120))

    return router
