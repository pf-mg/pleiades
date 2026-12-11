from typing import Any

from pydantic import BaseModel, ConfigDict, Field, model_validator

from server.legacy.worker_compat import resolve_worker_id, resolve_worker_name


class ErrorResponse(BaseModel):
    error: str
    message: str | None = None


class RuntimeSecurityReport(BaseModel):
    """Security report of one local runtime (``ollama`` or ``vllm``)."""

    model_config = ConfigDict(extra="allow")

    safe_to_use: bool = False
    warnings: list[str] = Field(default_factory=list)


class WorkerSecurity(BaseModel):
    """Per-runtime security reports sent by the Worker."""

    model_config = ConfigDict(extra="allow")

    ollama: RuntimeSecurityReport | None = None
    vllm: RuntimeSecurityReport | None = None


class WorkerModelInfo(BaseModel):
    """A model announced by a Worker, tagged with the runtime that serves it."""

    name: str
    runtime: str = "ollama"


class _WorkerIdentityMixin(BaseModel):
    """Accepts ``worker_id``/``node_id`` and ``worker_name``/``node_name``.

    ``worker_*`` wins when both are present. After validation both the new
    and the legacy attributes hold the resolved value.
    """

    worker_id: str | None = None
    node_id: str | None = None
    worker_name: str | None = None
    node_name: str | None = None

    @model_validator(mode="before")
    @classmethod
    def _normalize_identity(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        data = dict(data)
        worker_id = resolve_worker_id(data)
        worker_name = resolve_worker_name(data)
        if worker_id is not None:
            data["worker_id"] = worker_id
            data["node_id"] = worker_id
        if worker_name is not None:
            data["worker_name"] = worker_name
            data["node_name"] = worker_name
        return data


class WorkerRegisterRequest(_WorkerIdentityMixin):
    model_config = ConfigDict(extra="allow")

    local_api_url: str | None = None
    models: list[WorkerModelInfo] | None = None
    local_models: list[str] = Field(default_factory=list)
    locally_shared_models: list[str] = Field(default_factory=list)
    security: WorkerSecurity | None = None
    ollama_security: dict[str, Any] = Field(default_factory=dict)


class WorkerHeartbeatRequest(_WorkerIdentityMixin):
    model_config = ConfigDict(extra="allow")

    local_api_url: str | None = None
    models: list[WorkerModelInfo] | None = None
    local_models: list[str] = Field(default_factory=list)
    locally_shared_models: list[str] = Field(default_factory=list)
    security: WorkerSecurity | None = None
    ollama_security: dict[str, Any] = Field(default_factory=dict)


class ModelEntry(BaseModel):
    """Entry of ``GET /models``. Legacy and new count fields carry the same value."""

    model: str
    model_name: str
    display_name: str | None = None
    status: str
    active_safe_workers_count: int
    active_safe_nodes_count: int
    max_input_chars: int | None = None
    max_output_chars: int | None = None
    context_window_hint: int | None = None
    default_timeout_seconds: int | None = None

    @model_validator(mode="before")
    @classmethod
    def _mirror_counts(cls, data: Any) -> Any:
        if not isinstance(data, dict):
            return data
        data = dict(data)
        new = data.get("active_safe_workers_count")
        old = data.get("active_safe_nodes_count")
        value = new if new is not None else old
        if value is not None:
            data["active_safe_workers_count"] = value
            data["active_safe_nodes_count"] = value
        return data
