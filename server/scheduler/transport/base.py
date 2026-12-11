from dataclasses import dataclass
from typing import Protocol, Any
from server.legacy.models_orm import Job, Worker


@dataclass
class DispatchResult:
    ok: bool
    status: str
    response_text: str | None = None
    raw_response: dict[str, Any] | None = None
    error_type: str | None = None
    duration_ms: int = 0


class JobTransport(Protocol):
    async def dispatch(self, worker: Worker, job: Job, payload: dict, timeout_seconds: int) -> DispatchResult: ...
    async def health(self, worker: Worker) -> bool: ...
