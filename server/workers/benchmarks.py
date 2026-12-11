"""Model measurements from the workers (Requirement 24).

A measurement reaches the server in two ways, and both end in ``pleiades.model_benchmarks``:

* the worker CLI (``pleiades-worker benchmark <model>``) posts the result to
  ``POST /pleiades/worker/benchmarks`` with its Worker_Token;
* an administrator asks for a measurement with
  ``POST /pleiades/admin/workers/{worker_id}/benchmarks``. The hub sends ``benchmark`` to the worker,
  which runs it when no job is in progress and answers with ``benchmark_result`` on its WebSocket.

A level that does not fit is stored with ``fits = false`` and the free VRAM in ``peak_vram_gb``.
The module does not import the gateway, so it can be tested alone.
"""

from __future__ import annotations

import asyncio
import json
import logging
from datetime import datetime, timezone
from typing import Any, Callable, Optional, Protocol

from fastapi import APIRouter, Depends, HTTPException, Request
from pydantic import BaseModel, Field

from server.audit import AuditEvent, AuditSink, log_sink
from server.workers.protocol import BenchmarkResult, ProtocolError, parse_benchmark_result
from server.workers.registry import (
    ADMIN_ROUTE_PREFIX,
    WORKER_ROUTE_PREFIX,
    WorkerIdentity,
    WorkerRegistry,
    worker_dependency,
)

logger = logging.getLogger(__name__)

BENCHMARK_PATH = f"{WORKER_ROUTE_PREFIX}/benchmarks"
MAX_BENCHMARK_BODY_BYTES = 64 * 1024


class BenchmarkStore(Protocol):
    async def add(self, worker_id: str, result: BenchmarkResult, at: datetime) -> int:
        """Store one row per level. Returns the number of rows."""
        ...


class MemoryBenchmarkStore:
    """In-process store, for tests."""

    def __init__(self) -> None:
        self.rows: list[dict[str, Any]] = []

    async def add(self, worker_id: str, result: BenchmarkResult, at: datetime) -> int:
        for level in result.levels:
            self.rows.append(
                {
                    "worker_id": worker_id,
                    "model": result.model,
                    "runtime": result.runtime,
                    "concurrency": level.concurrency,
                    "tokens_per_second": level.tokens_per_second,
                    "ttft_p50_ms": level.ttft_p50_ms,
                    "ttft_p95_ms": level.ttft_p95_ms,
                    "peak_vram_gb": level.peak_vram_gb,
                    "fits": level.fits,
                    "at": at,
                }
            )
        return len(result.levels)


class PostgresBenchmarkStore:
    """``pleiades.model_benchmarks`` through SQLAlchemy, run in a worker thread."""

    def __init__(self, database_url: str) -> None:
        from sqlalchemy import create_engine  # noqa: PLC0415

        from server.database import sqlalchemy_url  # noqa: PLC0415

        self._engine = create_engine(sqlalchemy_url(database_url), pool_pre_ping=True, pool_size=2, max_overflow=0)

    async def add(self, worker_id: str, result: BenchmarkResult, at: datetime) -> int:
        return await asyncio.to_thread(self._add, worker_id, result, at)

    def _add(self, worker_id: str, result: BenchmarkResult, at: datetime) -> int:
        from sqlalchemy import text  # noqa: PLC0415

        if not result.levels:
            return 0
        rows = [
            {
                "w": worker_id,
                "m": result.model,
                "r": result.runtime,
                "c": level.concurrency,
                "tps": level.tokens_per_second,
                "p50": level.ttft_p50_ms,
                "p95": level.ttft_p95_ms,
                "vram": level.peak_vram_gb,
                "fits": level.fits,
                "at": at,
            }
            for level in result.levels
        ]
        with self._engine.begin() as conn:
            conn.execute(
                text(
                    'INSERT INTO "pleiades"."model_benchmarks" '
                    "(worker_id, model, runtime, concurrency, tokens_per_second, ttft_p50_ms, ttft_p95_ms, peak_vram_gb, fits, at) "
                    "VALUES (:w, :m, :r, :c, :tps, :p50, :p95, :vram, :fits, :at)"
                ),
                rows,
            )
        return len(rows)


def benchmark_recorder(
    store: BenchmarkStore, *, clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc)
) -> Callable[[str, BenchmarkResult], Any]:
    """The hub callback for ``benchmark_result``: stores the levels, or logs the error code the worker sent."""

    async def record(worker_id: str, result: BenchmarkResult) -> None:
        if result.error:
            logger.warning("worker %s could not measure a model: %s", worker_id, result.error)
            return
        stored = await store.add(worker_id, result, clock())
        logger.info("worker %s: stored %d benchmark levels", worker_id, stored)

    return record


class BenchmarkRequestIn(BaseModel):
    model: str = Field(min_length=1, max_length=200)


def build_router(
    registry: WorkerRegistry,
    store: BenchmarkStore,
    hub: Optional[Any] = None,
    *,
    admin_dependency: Optional[Callable[..., Any]] = None,
    audit: AuditSink = log_sink,
) -> APIRouter:
    """The worker route that receives a result (port 4001) and the administrator route that asks for one (port 4443)."""
    if admin_dependency is None:
        from server.auth.ip_allowlist import _default_admin_dependency  # noqa: PLC0415

        admin_dependency = _default_admin_dependency()
    require_worker = worker_dependency(registry)
    router = APIRouter(tags=["pleiades"])

    def origin(request: Request) -> str:
        return request.client.host if request.client else ""

    @router.post(BENCHMARK_PATH, status_code=201)
    async def receive(request: Request, worker: WorkerIdentity = Depends(require_worker)) -> dict[str, Any]:
        raw = await request.body()
        if len(raw) > MAX_BENCHMARK_BODY_BYTES:
            raise HTTPException(413, detail={"code": "invalid_request", "message": "The result is too large."})
        try:
            message = json.loads(raw)
            if not isinstance(message, dict):
                raise ProtocolError("the body must be an object")
            result = parse_benchmark_result(message)
        except (ValueError, ProtocolError) as exc:
            raise HTTPException(400, detail={"code": "invalid_request", "message": str(exc)[:200]}) from None
        if result.error:
            raise HTTPException(400, detail={"code": "invalid_request", "message": "A failed measurement has no levels to store."})
        stored = await store.add(worker.id, result, datetime.now(timezone.utc))
        await audit(AuditEvent(worker.owner_email or "worker", "benchmark.record", worker.id, origin(request), "success"))
        return {"stored": stored}

    @router.post(f"{ADMIN_ROUTE_PREFIX}/{{worker_id}}/benchmarks", status_code=202)
    async def request_measurement(
        worker_id: str, body: BenchmarkRequestIn, request: Request, actor: str = Depends(admin_dependency)
    ) -> dict[str, Any]:
        if hub is None or not await hub.request_benchmark(worker_id, body.model):
            raise HTTPException(409, detail={"code": "worker_unavailable", "message": "The worker is not connected."})
        await audit(
            AuditEvent(actor, "benchmark.request", worker_id, origin(request), "success", {"model": body.model})
        )
        return {"worker_id": worker_id, "model": body.model, "requested": True}

    return router
