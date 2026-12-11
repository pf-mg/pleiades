from datetime import datetime, timezone
from sqlalchemy import Boolean, DateTime, ForeignKey, Integer, String, Text, UniqueConstraint
from sqlalchemy.orm import Mapped, mapped_column, synonym
from server.legacy.database import Base
from server.privacy.sanitizer import REDACTED


# Datetime rule: columns are plain DateTime (no timezone=True), so SQLite drops
# tzinfo on write and returns NAIVE values (stored as UTC) on read, even when an
# aware value was saved. Use now() for new values (aware UTC) and always pass
# values read from the DB through as_aware_utc() before comparing/subtracting.
def now() -> datetime:
    return datetime.now(timezone.utc)


def as_aware_utc(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    if value.tzinfo is None:
        return value.replace(tzinfo=timezone.utc)
    return value.astimezone(timezone.utc)


class Application(Base):
    __tablename__ = "applications"
    application_id: Mapped[str] = mapped_column(String, primary_key=True)
    name: Mapped[str] = mapped_column(String, unique=True, index=True)
    description: Mapped[str] = mapped_column(Text, default="")
    owner_id: Mapped[str] = mapped_column(String, default="local")
    system_id: Mapped[str] = mapped_column(String, default="demo")
    status: Mapped[str] = mapped_column(String, default="active")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    created_by: Mapped[str] = mapped_column(String, default="system")
    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    requests_per_minute: Mapped[int] = mapped_column(Integer, default=60)
    max_concurrent_jobs: Mapped[int] = mapped_column(Integer, default=3)
    max_payload_size_mb: Mapped[int] = mapped_column(Integer, default=10)
    linked_node_id: Mapped[str | None] = mapped_column(String, nullable=True)
    application_type: Mapped[str] = mapped_column(String, default="external")


class ApiKey(Base):
    __tablename__ = "api_keys"
    key_id: Mapped[str] = mapped_column(String, primary_key=True)
    application_id: Mapped[str] = mapped_column(String, ForeignKey("applications.application_id"))
    key_name: Mapped[str] = mapped_column(String, default="default")
    key_prefix: Mapped[str] = mapped_column(String, index=True)
    key_hash: Mapped[str] = mapped_column(String)
    scopes: Mapped[str] = mapped_column(Text, default="chat:write,jobs:read,models:read,files:upload")
    status: Mapped[str] = mapped_column(String, default="active")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    created_by: Mapped[str] = mapped_column(String, default="system")
    revoked_by: Mapped[str | None] = mapped_column(String, nullable=True)
    is_auto_generated: Mapped[bool] = mapped_column(Boolean, default=False)


class CentralModelWhitelist(Base):
    __tablename__ = "central_model_whitelist"
    model_id: Mapped[str] = mapped_column(String, primary_key=True)
    model_name: Mapped[str] = mapped_column(String, unique=True, index=True)
    display_name: Mapped[str] = mapped_column(String)
    description: Mapped[str] = mapped_column(Text, default="")
    provider_hint: Mapped[str] = mapped_column(String, default="ollama")
    family: Mapped[str] = mapped_column(String, default="")
    size_hint: Mapped[str] = mapped_column(String, default="")
    status: Mapped[str] = mapped_column(String, default="approved")
    is_enabled: Mapped[bool] = mapped_column(Boolean, default=True)
    max_input_chars: Mapped[int] = mapped_column(Integer, default=24000)
    max_output_chars: Mapped[int] = mapped_column(Integer, default=4000)
    context_window_hint: Mapped[int] = mapped_column(Integer, default=8192)
    default_timeout_seconds: Mapped[int] = mapped_column(Integer, default=120)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    created_by: Mapped[str] = mapped_column(String, default="system")
    notes: Mapped[str] = mapped_column(Text, default="")


# Worker / WorkerModel: logical ORM names. Physical table and column names
# (nodes, node_models, node_id, node_name, ollama_*) are kept so the database
# stays readable by the previous Server version (see docs/decisions.md).
# `node_id` / `node_name` remain as synonyms and `Node` / `NodeModel` as class
# aliases during the transition period.
class Worker(Base):
    __tablename__ = "nodes"
    worker_id: Mapped[str] = mapped_column("node_id", String, primary_key=True)
    worker_name: Mapped[str] = mapped_column("node_name", String, index=True)
    status: Mapped[str] = mapped_column(String, default="active")
    local_api_url: Mapped[str] = mapped_column(String, default="")
    local_api_shared_secret: Mapped[str] = mapped_column(String, default="")
    last_heartbeat_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    ollama_safe_to_use: Mapped[bool] = mapped_column(Boolean, default=False)
    ollama_security_json: Mapped[str] = mapped_column(Text, default="{}")
    vllm_safe_to_use: Mapped[bool] = mapped_column(Boolean, default=False, server_default="0")
    vllm_security_json: Mapped[str] = mapped_column(Text, default="{}", server_default="{}")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)

    node_id = synonym("worker_id")
    node_name = synonym("worker_name")


class WorkerModel(Base):
    __tablename__ = "node_models"
    __table_args__ = (UniqueConstraint("node_id", "model_name", "runtime"),)
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    worker_id: Mapped[str] = mapped_column("node_id", String, index=True)
    model_name: Mapped[str] = mapped_column(String, index=True)
    runtime: Mapped[str] = mapped_column(String, default="ollama", server_default="ollama")
    locally_available: Mapped[bool] = mapped_column(Boolean, default=True)
    locally_shared: Mapped[bool] = mapped_column(Boolean, default=False)
    centrally_allowed: Mapped[bool] = mapped_column(Boolean, default=False)
    available_for_inference: Mapped[bool] = mapped_column(Boolean, default=False)
    last_seen_at: Mapped[datetime] = mapped_column(DateTime, default=now)

    node_id = synonym("worker_id")


# Transition aliases (removed together with the legacy routes).
Node = Worker
NodeModel = WorkerModel

class Job(Base):
    __tablename__ = "jobs"
    job_id: Mapped[str] = mapped_column(String, primary_key=True)
    application_id: Mapped[str] = mapped_column(String, index=True)
    api_key_id: Mapped[str] = mapped_column(String, index=True)
    application_type: Mapped[str] = mapped_column(String, default="external")
    linked_node_id: Mapped[str | None] = mapped_column(String, nullable=True)
    owner_id: Mapped[str] = mapped_column(String)
    system_id: Mapped[str] = mapped_column(String)
    session_id: Mapped[str | None] = mapped_column(String, nullable=True)
    model: Mapped[str] = mapped_column(String, index=True)
    status: Mapped[str] = mapped_column(String, default="queued")
    created_at: Mapped[datetime] = mapped_column(DateTime, default=now)
    started_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime, nullable=True)
    node_id: Mapped[str | None] = mapped_column(String, nullable=True)
    duration_ms: Mapped[int] = mapped_column(Integer, default=0)
    input_size_chars: Mapped[int] = mapped_column(Integer, default=0)
    output_size_chars: Mapped[int] = mapped_column(Integer, default=0)
    error_type: Mapped[str | None] = mapped_column(String, nullable=True)
    error_message_sanitized: Mapped[str | None] = mapped_column(Text, nullable=True)
    ollama_security_status: Mapped[str] = mapped_column(Text, default="{}")
    prompt: Mapped[str] = mapped_column(Text, default=REDACTED)
    response: Mapped[str] = mapped_column(Text, default=REDACTED)
    file_text: Mapped[str] = mapped_column(Text, default=REDACTED)
    raw_payload: Mapped[str] = mapped_column(Text, default=REDACTED)
    raw_request: Mapped[str] = mapped_column(Text, default=REDACTED)
    raw_response: Mapped[str] = mapped_column(Text, default=REDACTED)
