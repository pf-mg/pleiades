import json
import secrets
from contextlib import asynccontextmanager
from uuid import uuid4
from fastapi import Depends, FastAPI, Header, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session
from .api_keys import create_api_key, revoke_key
from .auth import AuthContext, authenticate, require_admin, require_application, require_node
from .bootstrap import bootstrap_seed
from .config import get_settings
from .database import SessionLocal, get_db, init_db
from .logging_config import configure_logging
from .model_governance import available_models, detected_models
from .models_orm import ApiKey, Application, CentralModelWhitelist, Job, Node, NodeModel, as_aware_utc, now
from .orchestrator.jobs import create_job, dispatch_job
from .sanitizer import REDACTED, redact_if_disabled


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


app = FastAPI(title="PLEIADES Server", version="0.1.0", lifespan=lifespan)
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])


def job_view(job: Job) -> dict:
    settings = get_settings()
    return {
        "job_id": job.job_id,
        "application_id": job.application_id,
        "api_key_id": job.api_key_id,
        "application_type": job.application_type,
        "linked_node_id": job.linked_node_id,
        "owner_id": job.owner_id,
        "system_id": job.system_id,
        "session_id": job.session_id,
        "model": job.model,
        "status": job.status,
        "node_id": job.node_id,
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
    return {"ok": True, "component": "pleiades-server", "version": "0.1.0"}


@app.get("/models")
def models(ctx: AuthContext = Depends(require_application("models:read")), db: Session = Depends(get_db)):
    return {"data": available_models(db)}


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
    return {"job_id": row.job_id, "status": row.status, "response": job_view(row)["response"], "node_id": row.node_id, "duration_ms": row.duration_ms}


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
    content = job_view(row)["response"]
    completion = {
        "id": row.job_id,
        "object": "chat.completion",
        "created": int(as_aware_utc(row.created_at).timestamp()),
        "model": row.model,
        "choices": [{"index": 0, "message": {"role": "assistant", "content": content}, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": 0, "completion_tokens": 0, "total_tokens": 0},
        "pleiades": {"job_id": row.job_id, "node_id": row.node_id, "duration_ms": row.duration_ms, "application_id": row.application_id, "redacted": content == REDACTED},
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


@app.post("/register")
def register(payload: dict, ctx: AuthContext = Depends(require_node), db: Session = Depends(get_db)):
    node_id = payload.get("node_id") or f"node-{uuid4().hex[:8]}"
    node = db.get(Node, node_id) or Node(node_id=node_id, node_name=payload.get("node_name", node_id))
    if not node.local_api_shared_secret:
        node.local_api_shared_secret = secrets.token_urlsafe(32)
    node.node_name = payload.get("node_name", node.node_name)
    node.local_api_url = payload.get("local_api_url", node.local_api_url)
    node.last_heartbeat_at = now()
    sec = payload.get("ollama_security", {})
    node.ollama_safe_to_use = bool(sec.get("safe_to_use", False))
    if not db.get(Node, node_id):
        db.add(node)
    db.commit()
    return {"node_id": node.node_id, "local_api_shared_secret": node.local_api_shared_secret}


@app.post("/heartbeat")
def heartbeat(payload: dict, ctx: AuthContext = Depends(require_node), db: Session = Depends(get_db)):
    node = db.get(Node, payload["node_id"])
    if not node:
        raise HTTPException(404, detail={"error": "node_not_registered"})
    node.last_heartbeat_at = now()
    node.local_api_url = payload.get("local_api_url", node.local_api_url)
    sec = payload.get("ollama_security", {})
    node.ollama_safe_to_use = bool(sec.get("safe_to_use", False))
    local = set(payload.get("local_models", []))
    shared = set(payload.get("locally_shared_models", []))
    for name in local:
        nm = db.query(NodeModel).filter(NodeModel.node_id == node.node_id, NodeModel.model_name == name).first()
        if not nm:
            nm = NodeModel(node_id=node.node_id, model_name=name)
            db.add(nm)
        nm.locally_available = True
        nm.locally_shared = name in shared
        nm.centrally_allowed = db.query(CentralModelWhitelist).filter(CentralModelWhitelist.model_name == name, CentralModelWhitelist.is_enabled.is_(True)).first() is not None
        nm.last_seen_at = now()
    db.commit()
    return {"ok": True, "server_allowed_models": [m["model"] for m in available_models(db)]}


@app.post("/jobs/{job_id}/result")
def job_result(job_id: str, payload: dict, ctx: AuthContext = Depends(require_node), db: Session = Depends(get_db)):
    row = db.get(Job, job_id)
    if not row:
        raise HTTPException(404, detail={"error": "not_found"})
    if row.status == "timed_out":
        return {"ok": True, "late_result_discarded": True}
    settings = get_settings()
    row.status = "success" if payload.get("ok", True) else "failed"
    row.response = redact_if_disabled(payload.get("response", ""), settings.store_responses)
    row.output_size_chars = len(payload.get("response", ""))
    row.finished_at = now()
    db.commit()
    return {"ok": True}


@app.get("/node/server-model-policy")
def server_policy(ctx: AuthContext = Depends(require_node), db: Session = Depends(get_db)):
    return {"allowed_models": [m["model"] for m in available_models(db)]}


@app.post("/node/console-key")
def console_key(payload: dict, ctx: AuthContext = Depends(require_node), db: Session = Depends(get_db)):
    settings = get_settings()
    node_id = payload["node_id"]
    name = f"{settings.node_console_app_prefix}-{payload.get('node_name', node_id)}"
    app_row = db.query(Application).filter(Application.name == name).first()
    if not app_row:
        app_row = Application(application_id=f"app-{uuid4().hex[:12]}", name=name, description=f"Prompt Console local do Node {node_id}.", owner_id="local", system_id="pleiades-node-console", linked_node_id=node_id, application_type="node_console", requests_per_minute=30, max_concurrent_jobs=1, max_payload_size_mb=5)
        db.add(app_row)
        db.commit()
    active_key = db.query(ApiKey).filter(ApiKey.application_id == app_row.application_id, ApiKey.status == "active", ApiKey.is_auto_generated.is_(True)).first()
    if active_key and not payload.get("regenerate"):
        return {"application_id": app_row.application_id, "api_key_id": active_key.key_id, "key_prefix": active_key.key_prefix, "api_key": None, "created": False}
    if active_key:
        revoke_key(db, active_key.key_id, "node")
    key_row, plain = create_api_key(db, app_row.application_id, "node-console", is_auto_generated=True)
    return {"application_id": app_row.application_id, "api_key_id": key_row.key_id, "key_prefix": key_row.key_prefix, "api_key": plain, "created": True}


@app.get("/admin/applications")
def admin_apps(ctx: AuthContext = Depends(require_admin), db: Session = Depends(get_db)):
    return {"data": [{"application_id": a.application_id, "name": a.name, "description": a.description, "owner_id": a.owner_id, "system_id": a.system_id, "status": a.status, "is_active": a.is_active, "requests_per_minute": a.requests_per_minute, "max_concurrent_jobs": a.max_concurrent_jobs, "max_payload_size_mb": a.max_payload_size_mb, "linked_node_id": a.linked_node_id, "application_type": a.application_type} for a in db.query(Application).all()]}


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


@app.get("/admin/nodes")
def admin_nodes(ctx: AuthContext = Depends(require_admin), db: Session = Depends(get_db)):
    return {"data": [{"node_id": n.node_id, "node_name": n.node_name, "local_api_url": n.local_api_url, "ollama_safe_to_use": n.ollama_safe_to_use, "last_heartbeat_at": n.last_heartbeat_at} for n in db.query(Node).all()]}


@app.get("/admin/jobs")
def admin_jobs(ctx: AuthContext = Depends(require_admin), db: Session = Depends(get_db)):
    return {"data": [job_view(j) for j in db.query(Job).order_by(Job.created_at.desc()).limit(200).all()]}
