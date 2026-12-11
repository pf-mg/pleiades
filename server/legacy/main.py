import json
import secrets
from contextlib import asynccontextmanager
from uuid import uuid4
from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session
from server.legacy.api_keys import create_api_key, revoke_key
from server.legacy.auth import AuthContext, authenticate, require_admin, require_application, require_worker
from server.legacy.api import admin as admin_api
from server.workers import worker as worker_api
from server.legacy.api import worker_legacy
from server.legacy.bootstrap import bootstrap_seed
from server.legacy.config import get_settings
from server.legacy.database import SessionLocal, get_db, init_db
from server.logging_config import configure_logging
from server.governance.model_governance import available_models, detected_models
from server.legacy.models_orm import ApiKey, Application, CentralModelWhitelist, Job, Worker, WorkerModel, as_aware_utc, now
from server.scheduler.jobs import create_job, dispatch_job
from server.privacy.sanitizer import REDACTED, redact_if_disabled
from server.legacy.worker_compat import dual_worker_fields, resolve_worker_id, resolve_worker_name
from server.legacy.worker_console import WORKER_CONSOLE_TYPE, normalize_application_type


configure_logging()


@asynccontextmanager
async def lifespan(app: FastAPI):
    init_db()
    db = SessionLocal()
    try:
        bootstrap_seed(db)
    finally:
        db.close()
    yield


app = FastAPI(title="PLEIADES Server", version="1.0.0", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])
app.include_router(worker_api.router)
app.include_router(worker_legacy.router)
app.include_router(admin_api.router)


def requester_response(job: Job):
    """Answer for the application that made the request (not subject to the store policy)."""
    live = getattr(job, "live_response", None)
    return live if live is not None else job_view(job)["response"]


def job_view(job: Job) -> dict:
    settings = get_settings()
    return {
        "job_id": job.job_id,
        "application_id": job.application_id,
        "api_key_id": job.api_key_id,
        "application_type": normalize_application_type(job.application_type),
        "linked_worker_id": job.linked_node_id,
        "linked_node_id": job.linked_node_id,  # legacy field (transition period)
        "owner_id": job.owner_id,
        "system_id": job.system_id,
        "session_id": job.session_id,
        "model": job.model,
        "status": job.status,
        **dual_worker_fields(job.node_id),
        "duration_ms": job.duration_ms,
        "input_size_chars": job.input_size_chars,
        "output_size_chars": job.output_size_chars,
        "error_type": job.error_type,
        "error_message_sanitized": job.error_message_sanitized,
        "prompt": redact_if_disabled(job.prompt if job.prompt != REDACTED else None, settings.display_prompts),
        "response": redact_if_disabled(job.response if job.response != REDACTED else None, settings.display_responses),
        "file_text": redact_if_disabled(job.file_text if job.file_text != REDACTED else None, settings.display_file_text),
        "raw_payload": redact_if_disabled(job.raw_payload if job.raw_payload != REDACTED else None, settings.display_raw_payloads),
    }


@app.get("/health")
def health():
    return {"ok": True, "component": "pleiades-server", "version": "1.0.0"}


@app.get("/models")
def models(ctx: AuthContext = Depends(require_application("models:read")), db: Session = Depends(get_db)):
    return {"data": available_models(db)}


@app.get("/v1/models")
def openai_models(ctx: AuthContext = Depends(require_application("models:read")), db: Session = Depends(get_db)):
    """OpenAI-format model list, so OpenAI-compatible clients (Rocket web) can list models."""
    return {"object": "list", "data": [{"id": m["model"], "object": "model", "created": 0, "owned_by": "pleiades"} for m in available_models(db)]}


@app.get("/jobs")
def jobs(ctx: AuthContext = Depends(require_application("jobs:read")), db: Session = Depends(get_db)):
    q = db.query(Job)
    if ctx.credential_type == "application":
        q = q.filter(Job.application_id == ctx.application_id)
    return {"data": [job_view(j) for j in q.order_by(Job.created_at.desc()).limit(100).all()]}


@app.get("/jobs/{job_id}")
def job(job_id: str, ctx: AuthContext = Depends(require_application("jobs:read")), db: Session = Depends(get_db)):
    row = db.get(Job, job_id)
    if not row:
        raise HTTPException(404, detail={"error": "not_found"})
    if ctx.credential_type == "application" and row.application_id != ctx.application_id:
        raise HTTPException(403, detail={"error": "forbidden"})
    return job_view(row)


@app.post("/chat")
async def chat(request: Request, x_pleiades_async: str | None = Header(None), x_pleiades_timeout_seconds: int | None = Header(None), ctx: AuthContext = Depends(require_application("chat:write")), db: Session = Depends(get_db)):
    body = await request.json()
    if body.get("stream"):
        raise HTTPException(400, detail={"error": "streaming_not_supported"})
    prompt = body.get("prompt") or "\n".join(m.get("content", "") for m in body.get("messages", []))
    row = create_job(db, ctx, body["model"], prompt, body.get("session_id"), body)
    if str(x_pleiades_async).lower() == "true":
        return {"job_id": row.job_id, "status": "queued"}
    row = await dispatch_job(db, row, prompt, x_pleiades_timeout_seconds)
    if row.status == "timed_out":
        raise HTTPException(504, detail={"error": "job_timed_out"})
    return {"job_id": row.job_id, "status": row.status, "response": requester_response(row), **dual_worker_fields(row.node_id), "duration_ms": row.duration_ms}


@app.post("/v1/chat/completions")
async def openai_chat(request: Request, x_pleiades_async: str | None = Header(None), x_pleiades_timeout_seconds: int | None = Header(None), ctx: AuthContext = Depends(require_application("chat:write")), db: Session = Depends(get_db)):
    body = await request.json()
    stream = bool(body.get("stream"))
    prompt = "\n".join(f"{m.get('role','user')}: {m.get('content','')}" for m in body.get("messages", []))
    row = create_job(db, ctx, body["model"], prompt, body.get("session_id"), body)
    if str(x_pleiades_async).lower() == "true":
        return {"job_id": row.job_id, "status": "queued"}
    row = await dispatch_job(db, row, prompt, x_pleiades_timeout_seconds)
    if row.status == "timed_out":
        raise HTTPException(504, detail={"error": "job_timed_out"})
    content = requester_response(row)
    completion = {
        "id": row.job_id,
        "object": "chat.completion",
        "created": int(as_aware_utc(row.created_at).timestamp()),
        "model": row.model,
        "choices": [{"index": 0, "message": {"role": "assistant", "content": content}, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
        "pleiades": {"job_id": row.job_id, **dual_worker_fields(row.node_id), "duration_ms": row.duration_ms, "application_id": row.application_id, "redacted": row.response == REDACTED},
    }
    if stream:
        return StreamingResponse(openai_completion_sse(completion), media_type="text/event-stream")
    return completion


def openai_completion_sse(completion: dict):
    choice = completion["choices"][0]
    content = choice["message"]["content"]
    yield "data: " + json.dumps({
        "id": completion["id"],
        "object": "chat.completion.chunk",
        "created": completion["created"],
        "model": completion["model"],
        "choices": [{"index": 0, "delta": {"role": "assistant", "content": content}, "finish_reason": None}],
    }) + "\n\n"
    yield "data: " + json.dumps({
        "id": completion["id"],
        "object": "chat.completion.chunk",
        "created": completion["created"],
        "model": completion["model"],
        "choices": [{"index": 0, "delta": {}, "finish_reason": choice["finish_reason"]}],
    }) + "\n\n"
    yield "data: [DONE]\n\n"


@app.get("/admin/applications")
def admin_apps(ctx: AuthContext = Depends(require_admin), db: Session = Depends(get_db)):
    return {"data": [{"application_id": a.application_id, "name": a.name, "description": a.description, "owner_id": a.owner_id, "system_id": a.system_id, "status": a.status, "is_active": a.is_active, "requests_per_minute": a.requests_per_minute, "max_concurrent_jobs": a.max_concurrent_jobs, "max_payload_size_mb": a.max_payload_size_mb, "linked_worker_id": a.linked_node_id, "linked_node_id": a.linked_node_id, "application_type": normalize_application_type(a.application_type)} for a in db.query(Application).all()]}


@app.post("/admin/applications")
def admin_create_app(payload: dict, ctx: AuthContext = Depends(require_admin), db: Session = Depends(get_db)):
    app_row = Application(application_id=f"app-{uuid4().hex[:12]}", name=payload["name"], description=payload.get("description", ""), owner_id=payload.get("owner_id", "local"), system_id=payload.get("system_id", payload["name"]), application_type=payload.get("application_type", "external"))
    db.add(app_row)
    db.commit()
    return {"application_id": app_row.application_id}


@app.get("/admin/applications/{application_id}")
def admin_get_app(application_id: str, ctx: AuthContext = Depends(require_admin), db: Session = Depends(get_db)):
    a = db.get(Application, application_id)
    if not a:
        raise HTTPException(404, detail={"error": "not_found"})
    return {"application_id": a.application_id, "name": a.name, "status": a.status, "is_active": a.is_active}


@app.patch("/admin/applications/{application_id}")
def admin_patch_app(application_id: str, payload: dict, ctx: AuthContext = Depends(require_admin), db: Session = Depends(get_db)):
    a = db.get(Application, application_id)
    if not a:
        raise HTTPException(404, detail={"error": "not_found"})
    for key in ("description", "status", "is_active", "requests_per_minute", "max_concurrent_jobs", "max_payload_size_mb"):
        if key in payload:
            setattr(a, key, payload[key])
    db.commit()
    return {"ok": True}


@app.delete("/admin/applications/{application_id}")
def admin_delete_app(application_id: str, ctx: AuthContext = Depends(require_admin), db: Session = Depends(get_db)):
    a = db.get(Application, application_id)
    if a:
        a.status = "inactive"
        a.is_active = False
        db.commit()
    return {"ok": True}


@app.get("/admin/applications/{application_id}/keys")
def admin_keys(application_id: str, ctx: AuthContext = Depends(require_admin), db: Session = Depends(get_db)):
    rows = db.query(ApiKey).filter(ApiKey.application_id == application_id).all()
    return {"data": [{"key_id": k.key_id, "key_prefix": k.key_prefix, "status": k.status, "scopes": k.scopes, "created_at": k.created_at, "last_used_at": k.last_used_at, "is_auto_generated": k.is_auto_generated} for k in rows]}


@app.post("/admin/applications/{application_id}/keys")
def admin_create_key(application_id: str, payload: dict | None = None, ctx: AuthContext = Depends(require_admin), db: Session = Depends(get_db)):
    key, plain = create_api_key(db, application_id, scopes=(payload or {}).get("scopes", "chat:write,jobs:read,models:read,files:upload"))
    return {"key_id": key.key_id, "key_prefix": key.key_prefix, "api_key": plain}


@app.delete("/admin/applications/{application_id}/keys/{key_id}")
def admin_revoke_key(application_id: str, key_id: str, ctx: AuthContext = Depends(require_admin), db: Session = Depends(get_db)):
    return {"revoked": revoke_key(db, key_id)}


@app.get("/admin/models/detected")
def admin_detected(ctx: AuthContext = Depends(require_admin), db: Session = Depends(get_db)):
    return {"data": detected_models(db)}


@app.get("/admin/models/whitelist")
def admin_whitelist(ctx: AuthContext = Depends(require_admin), db: Session = Depends(get_db)):
    return {"data": [{"model_id": m.model_id, "model_name": m.model_name, "display_name": m.display_name, "status": m.status, "is_enabled": m.is_enabled, "max_input_chars": m.max_input_chars, "max_output_chars": m.max_output_chars, "context_window_hint": m.context_window_hint, "default_timeout_seconds": m.default_timeout_seconds} for m in db.query(CentralModelWhitelist).all()]}


@app.post("/admin/models/whitelist")
def admin_add_model(payload: dict, ctx: AuthContext = Depends(require_admin), db: Session = Depends(get_db)):
    row = CentralModelWhitelist(model_id=f"model-{uuid4().hex[:12]}", model_name=payload["model_name"], display_name=payload.get("display_name", payload["model_name"]), description=payload.get("description", ""), status=payload.get("status", "approved"), is_enabled=payload.get("is_enabled", True), max_input_chars=payload.get("max_input_chars", 24000), max_output_chars=payload.get("max_output_chars", 4000), context_window_hint=payload.get("context_window_hint", 8192), default_timeout_seconds=payload.get("default_timeout_seconds", 120))
    db.add(row)
    db.commit()
    return {"model_id": row.model_id}


@app.patch("/admin/models/whitelist/{model_id}")
def admin_patch_model(model_id: str, payload: dict, ctx: AuthContext = Depends(require_admin), db: Session = Depends(get_db)):
    row = db.get(CentralModelWhitelist, model_id)
    if not row:
        raise HTTPException(404, detail={"error": "not_found"})
    for key in ("display_name", "description", "status", "is_enabled", "max_input_chars", "max_output_chars", "context_window_hint", "default_timeout_seconds", "notes"):
        if key in payload:
            setattr(row, key, payload[key])
    db.commit()
    return {"ok": True}


@app.delete("/admin/models/whitelist/{model_id}")
def admin_delete_model(model_id: str, ctx: AuthContext = Depends(require_admin), db: Session = Depends(get_db)):
    row = db.get(CentralModelWhitelist, model_id)
    if row:
        row.is_enabled = False
        row.status = "disabled"
        db.commit()
    return {"ok": True}


@app.get("/admin/models/available")
def admin_available(ctx: AuthContext = Depends(require_admin), db: Session = Depends(get_db)):
    return {"data": available_models(db)}


@app.get("/admin/jobs")
def admin_jobs(ctx: AuthContext = Depends(require_admin), db: Session = Depends(get_db)):
    return {"data": [job_view(j) for j in db.query(Job).order_by(Job.created_at.desc()).limit(200).all()]}
