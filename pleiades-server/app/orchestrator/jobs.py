import json
import time
from datetime import datetime
from uuid import uuid4
from fastapi import HTTPException
from sqlalchemy.orm import Session
from ..auth import AuthContext
from ..config import get_settings
from ..model_governance import central_allowed
from ..models_orm import Application, Job
from ..rate_limit import rate_limiter
from ..sanitizer import REDACTED, redact_if_disabled
from .node_selector import select_node
from .transport.http_push import HttpPushTransport


def create_job(db: Session, ctx: AuthContext, model: str, prompt: str, session_id: str | None, raw: dict) -> Job:
    settings = get_settings()
    app = db.get(Application, ctx.application_id) if ctx.application_id else None
    if app:
        rate_limiter.check(app.application_id, app.requests_per_minute)
    cm = central_allowed(db, model)
    if not cm:
        raise HTTPException(status_code=400, detail={"error": "model_not_authorized", "message": "Modelo não autorizado pelo Orquestrador PLEIADES."})
    if len(prompt) > cm.max_input_chars:
        raise HTTPException(status_code=400, detail={"error": "input_too_long", "message": "Entrada excede o limite configurado para o modelo solicitado."})
    if not select_node(db, model):
        raise HTTPException(status_code=503, detail={"error": "model_unavailable", "message": "Modelo aprovado, mas sem nodo ativo e seguro disponível."})
    job = Job(
        job_id=f"job-{uuid4().hex[:12]}",
        application_id=ctx.application_id or "admin",
        api_key_id=ctx.api_key_id or "admin",
        application_type=ctx.application_type or "admin",
        linked_node_id=ctx.linked_node_id,
        owner_id=ctx.owner_id or "admin",
        system_id=ctx.system_id or "admin",
        session_id=session_id,
        model=model,
        input_size_chars=len(prompt),
        prompt=redact_if_disabled(prompt, settings.store_prompts),
        file_text=REDACTED,
        raw_payload=redact_if_disabled(json.dumps(raw), settings.store_raw_payloads),
        raw_request=redact_if_disabled(json.dumps(raw), settings.store_raw_payloads),
    )
    db.add(job)
    db.commit()
    db.refresh(job)
    return job


async def dispatch_job(db: Session, job: Job, prompt: str, timeout_seconds: int | None = None) -> Job:
    settings = get_settings()
    cm = central_allowed(db, job.model)
    timeout = cm.default_timeout_seconds if cm else 120
    if timeout_seconds:
        timeout = min(timeout, timeout_seconds)
    node = select_node(db, job.model)
    if not node:
        job.status = "failed"
        job.error_type = "model_unavailable"
        db.commit()
        return job
    job.status = "running"
    job.started_at = datetime.utcnow()
    job.node_id = node.node_id
    db.commit()
    result = await HttpPushTransport().dispatch(node, job, {"messages": [{"role": "user", "content": prompt}]}, timeout)
    job.finished_at = datetime.utcnow()
    job.duration_ms = result.duration_ms or int((time.time() - job.started_at.timestamp()) * 1000)
    if result.ok:
        job.status = "success"
        job.response = redact_if_disabled(result.response_text or "", settings.store_responses)
        job.raw_response = redact_if_disabled(json.dumps(result.raw_response or {}), settings.store_raw_payloads)
        job.output_size_chars = len(result.response_text or "")
    else:
        job.status = "timed_out" if result.status == "timed_out" else "failed"
        job.error_type = result.error_type
        job.error_message_sanitized = result.error_type
    db.commit()
    db.refresh(job)
    return job
