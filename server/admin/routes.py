"""Administrator routes behind the Pleiades panel screens.

Reads (the panel never writes through them):

* ``GET /pleiades/admin/cluster``: workers with hardware, models, load and local use, plus the upstreams without a GPU
.
* ``GET /pleiades/admin/jobs``: the queue and the latest jobs, without any payload.
* ``GET /pleiades/admin/models``: the policy (state and reason) and the sheet of each model, with the workers that
  can hold it.
* ``GET /pleiades/admin/benchmarks``: the latest measurement of each model on each worker.
* ``GET /pleiades/admin/allocations``: what each worker serves, and what waits for its owner.
* ``GET /pleiades/admin/quotas``: one page of users with the use in each window, and the local use apart. It takes
  ``search`` (e-mail, name or User_Id), ``sort``, ``order``, ``page`` and ``page_size``.
* ``GET /pleiades/admin/usage/summary``, ``/series``, ``/by-model``, ``/top`` and ``/export`` (CSV): usage for the last
  ``days`` days (1 to 90) and an optional ``user_id``. Days are days of ``PLEIADES_TIMEZONE``. Each export is
  written to the audit log as ``usage.export``.
* ``GET /pleiades/admin/auto``: how the Auto model chose, by tier and by model.
* ``GET /pleiades/admin/audit``: the audit log, filtered by person, action and period.

Writes (each one goes to the audit log through the service that owns it):

* ``PUT /pleiades/admin/models/state``, ``PUT`` and ``DELETE /pleiades/admin/models/profile``.
* ``PUT /pleiades/admin/workers/{worker_id}/allocation``. A refused allocation answers 409 with the
  required and the available VRAM.

The routes are not in the client or worker route lists, so only the admin listener serves them, and only to a gateway
administrator. The module does not import the gateway, so it can be tested alone.
"""

from __future__ import annotations

from dataclasses import asdict
from datetime import datetime, timedelta, timezone
from typing import Any, Awaitable, Callable, Mapping, Optional

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from pydantic import BaseModel, Field

from server.admin.reader import JOB_STATES, PanelReader, iso
from server.admin.user_detail import quota_windows
from server.admin.worker_rows import enrich_cluster_row
from server.admin.usage_query import (
    DEFAULT_PAGE_SIZE,
    DEFAULT_TOP,
    MAX_EXPORT_ROWS,
    MAX_PAGE_SIZE,
    MAX_TOP,
    UsageFilter,
    build_export_rows,
)
from server.audit import AuditEvent, AuditSink, log_sink
from server.governance.allocation import (
    AllocationItem,
    AllocationNotAllowed,
    AllocationRefused,
    AllocationService,
    UnknownWorker,
    fit_workers,
    parse_hardware,
)
from server.governance.catalog import (
    CAPABILITIES,
    CatalogService,
    InvalidCatalogInput,
    ModelProfile,
    ModelState,
    UnknownModel,
    VramRequired,
)
from server.governance.fit import preferred_runtime
from server.governance.llamacpp_options import OPTION_SPECS, known_builds
from server.quotas.limits import QuotaService
from server.workers.model_operations import ModelOperation
from server.workers.pause import active_pause
from server.workers.protocol import SUPPORTED_RUNTIMES

ROUTE_PREFIX = "/pleiades/admin"
DEFAULT_DAYS = 7
MAX_DAYS = 90
MAX_AUDIT_LIMIT = 500

Upstreams = Callable[[], list[dict[str, Any]]]


class StateIn(BaseModel):
    model: str = Field(min_length=1, max_length=200)
    state: str
    reason: Optional[str] = Field(default=None, max_length=500)


class ProfileIn(BaseModel):
    model: str = Field(min_length=1, max_length=200)
    family: Optional[str] = Field(default=None, max_length=100)
    size_b: Optional[float] = None
    quantization: Optional[str] = Field(default=None, max_length=50)
    context_window: Optional[int] = None
    vram_gb: dict[str, Any] = Field(default_factory=dict)
    capabilities: dict[str, bool] = Field(default_factory=dict)
    tier: int = 1
    multiplier: float = 1.0
    vllm_args: dict[str, Any] = Field(default_factory=dict)
    llamacpp_build: Optional[str] = Field(default=None, max_length=64)
    llamacpp_options: dict[str, Any] = Field(default_factory=dict)


class AllocationItemIn(BaseModel):
    model: str = Field(min_length=1, max_length=200)
    # Empty: the Worker picks by its preference (llama.cpp, Ollama, vLLM).
    runtime: str = Field(default="", max_length=40)


class AllocationIn(BaseModel):
    models: list[AllocationItemIn] = Field(default_factory=list, max_length=100)


def _bad_request(message: str) -> HTTPException:
    return HTTPException(400, detail={"code": "invalid_request", "message": message})


def _usage_filter(**values: Any) -> UsageFilter:
    """The validated filter of a usage route, or a 400 ``invalid_request`` for a value the contract refuses."""
    try:
        return UsageFilter(**values)
    except ValueError as exc:
        raise _bad_request(str(exc)) from None


def _profile_json(profile: Optional[ModelProfile]) -> Optional[dict[str, Any]]:
    if profile is None:
        return None
    return {
        "model": profile.model,
        "family": profile.family,
        "size_b": profile.size_b,
        "quantization": profile.quantization,
        "context_window": profile.context_window,
        "vram_gb": dict(profile.vram_gb),
        "capabilities": dict(profile.capabilities),
        "tier": profile.tier,
        "multiplier": profile.multiplier,
        "vllm_args": dict(profile.vllm_args),
        "llamacpp_build": profile.llamacpp_build,
        "llamacpp_options": dict(profile.llamacpp_options),
        "provisional": profile.provisional,
        "updated_by": profile.updated_by,
        "updated_at": iso(profile.updated_at),
    }


def _since(days: int) -> datetime:
    return datetime.now(timezone.utc) - timedelta(days=days)


def gateway_upstreams() -> list[dict[str, Any]]:
    """OpenAI-compatible providers configured in the gateway router, which have no GPU of ours.

    Only the name, the provider, the host and the configured concurrency limit are returned, never a key.
    """
    from urllib.parse import urlsplit  # noqa: PLC0415

    from litellm.proxy import proxy_server  # noqa: PLC0415

    from server.governance.model_catalog import ROUTER_MARK  # noqa: PLC0415

    router = getattr(proxy_server, "llm_router", None)
    out: list[dict[str, Any]] = []
    for entry in list(getattr(router, "model_list", None) or []):
        info = entry.get("model_info") if isinstance(entry, Mapping) else None
        if isinstance(info, Mapping) and info.get(ROUTER_MARK):
            continue
        params = entry.get("litellm_params") or {}
        base = params.get("api_base")
        host = urlsplit(base).hostname if isinstance(base, str) and base else None
        model = str(params.get("model") or "")
        out.append(
            {
                "name": str(entry.get("model_name") or model),
                "model": model,
                "provider": params.get("custom_llm_provider") or (model.split("/", 1)[0] if "/" in model else ""),
                "host": host,
                "max_concurrency": params.get("max_parallel_requests"),
            }
        )
    return out


def build_router(
    *,
    reader: PanelReader,
    catalog: Optional[CatalogService] = None,
    allocations: Optional[AllocationService] = None,
    quota: Optional[QuotaService] = None,
    audit_log: Optional[Any] = None,
    hub: Optional[Any] = None,
    upstreams: Optional[Upstreams] = None,
    admin_dependency: Optional[Callable[..., Any]] = None,
    audit_sink: AuditSink = log_sink,
    agent_updates: Optional[Any] = None,
    active_pushes: Optional[Callable[[], Awaitable[list[ModelOperation]]]] = None,
    clock: Callable[[], datetime] = lambda: datetime.now(timezone.utc),
) -> APIRouter:
    """``agent_updates`` (an ``AgentUpdateService``) and ``active_pushes`` add the update and push fields to the
    workers of ``/cluster`` (Requirement 16.10). The hub gives the number of installed models."""
    if admin_dependency is None:
        from server.auth.ip_allowlist import _default_admin_dependency  # noqa: PLC0415

        admin_dependency = _default_admin_dependency()
    router = APIRouter(prefix=ROUTE_PREFIX, tags=["pleiades"])
    get_upstreams = upstreams or (lambda: [])

    def origin(request: Request) -> str:
        return request.client.host if request.client else ""

    def _reported_runtimes(worker: dict[str, Any]) -> frozenset[str]:
        """Runtimes the worker reported: its ``hello`` when it is connected, plus the runtimes of the models it announced."""
        names = {m["runtime"] for m in worker.get("models") or [] if m.get("runtime")}
        if hub is not None and hasattr(hub, "runtimes_of"):
            names |= set(hub.runtimes_of(worker["id"]))
        return frozenset(names & set(SUPPORTED_RUNTIMES))

    # -- cluster --

    @router.get("/cluster")
    async def cluster(actor: str = Depends(admin_dependency)) -> dict[str, Any]:
        workers = await reader.workers(_since(30))
        connected = set(hub.connected()) if hub is not None else set()
        now = clock()
        summaries = (
            await agent_updates.summaries([(w["id"], w.get("agent_version")) for w in workers])
            if agent_updates is not None
            else {}
        )
        pushes = {op.worker_id: op for op in await active_pushes()} if active_pushes is not None else {}
        for worker in workers:
            worker["connected"] = worker["id"] in connected
            installed = hub.installed_models(worker["id"]) if hub is not None and hasattr(hub, "installed_models") else None
            enrich_cluster_row(
                worker,
                summary=summaries.get(worker["id"]),
                installed_count=None if installed is None else len(installed),
                active_push=pushes.get(worker["id"]),
                now=now,
            )
        try:
            external = get_upstreams()
        except Exception:  # noqa: BLE001 - the gateway router may not be ready; the cluster page still loads
            external = []
        return {"workers": workers, "upstreams": external, "server_time": now.isoformat()}

    @router.get("/jobs")
    async def jobs(
        state: Optional[str] = None, limit: int = Query(50, ge=1, le=200), actor: str = Depends(admin_dependency)
    ) -> dict[str, Any]:
        if state is not None and state not in JOB_STATES:
            raise _bad_request("Unknown job state.")
        return {"jobs": await reader.jobs(state, limit)}

    # -- catalog --

    if catalog is not None:

        @router.get("/models")
        async def models(actor: str = Depends(admin_dependency)) -> dict[str, Any]:
            entries = await catalog.list_models()
            profiles = {p.model: p for p in await catalog.list_profiles()}
            workers = await reader.workers(_since(30))
            now = clock()
            hardware = [
                parse_hardware(w["id"], w["hardware"], w["owner_user_id"]) for w in workers if active_pause(w, now) is None
            ]
            names = {w["id"]: w["name"] for w in workers}
            seen: dict[str, list[dict[str, Any]]] = {}
            for w in workers:
                for m in w["models"]:
                    seen.setdefault(m["model"], []).append(
                        {"worker_id": w["id"], "worker": w["name"], "runtime": m["runtime"], "loaded": m["loaded"]}
                    )
            out = []
            for entry in entries:
                profile = profiles.get(entry.model)
                fit = (
                    {
                        runtime: [{"id": wid, "name": names.get(wid, wid)} for wid in fit_workers(profile, runtime, hardware)]
                        for runtime in SUPPORTED_RUNTIMES
                    }
                    if profile is not None
                    else {}
                )
                out.append(
                    {
                        "model": entry.model,
                        "state": entry.state.value,
                        "reason": entry.reason,
                        "updated_by": entry.updated_by,
                        "updated_at": iso(entry.updated_at),
                        "profile": _profile_json(profile),
                        "fit_workers": fit,
                        "announced_by": seen.get(entry.model, []),
                    }
                )
            return {
                "models": out,
                "states": [s.value for s in ModelState],
                "runtimes": list(SUPPORTED_RUNTIMES),
                "capabilities": list(CAPABILITIES),
            }

        @router.put("/models/state")
        async def set_state(body: StateIn, request: Request, actor: str = Depends(admin_dependency)) -> dict[str, Any]:
            try:
                state = ModelState(body.state)
            except ValueError:
                raise _bad_request("Unknown model state.") from None
            try:
                entry = await catalog.set_state(body.model, state, actor=actor, reason=body.reason, origin_ip=origin(request))
            except UnknownModel:
                raise HTTPException(404, detail={"code": "not_found", "message": "Model not found."}) from None
            except VramRequired as exc:
                raise HTTPException(400, detail={"code": exc.code, "message": str(exc)}) from None
            except InvalidCatalogInput as exc:
                raise _bad_request(str(exc)) from None
            return {"model": entry.model, "state": entry.state.value, "reason": entry.reason}

        @router.put("/models/profile")
        async def save_profile(body: ProfileIn, request: Request, actor: str = Depends(admin_dependency)) -> dict[str, Any]:
            profile = ModelProfile(
                model=body.model,
                updated_by=actor,
                family=body.family,
                size_b=body.size_b,
                quantization=body.quantization,
                context_window=body.context_window,
                vram_gb=body.vram_gb,
                capabilities=body.capabilities,
                tier=body.tier,
                multiplier=body.multiplier,
                vllm_args=body.vllm_args,
                llamacpp_build=body.llamacpp_build,
                llamacpp_options=body.llamacpp_options,
            )
            try:
                stored = await catalog.save_profile(profile, actor=actor, origin_ip=origin(request))
            except InvalidCatalogInput as exc:
                raise _bad_request(str(exc)) from None
            return _profile_json(stored) or {}

        @router.get("/models/llamacpp")
        async def llamacpp_settings(actor: str = Depends(admin_dependency)) -> dict[str, Any]:
            """The builds of the Worker pin file and the allow-listed server options, for the profile form."""
            return {
                "builds": known_builds(),
                "options": {
                    key: ({"type": spec[0], "values": list(spec[1])} if spec[0] == "enum" else {"type": spec[0]} if spec[0] == "bool" else {"type": spec[0], "min": spec[1], "max": spec[2]})
                    for key, spec in OPTION_SPECS.items()
                },
            }

        @router.delete("/models/profile")
        async def delete_profile(
            request: Request, model: str = Query(min_length=1, max_length=200), actor: str = Depends(admin_dependency)
        ) -> dict[str, Any]:
            try:
                removed = await catalog.delete_profile(model, actor=actor, origin_ip=origin(request))
            except InvalidCatalogInput as exc:
                raise _bad_request(str(exc)) from None
            if not removed:
                raise HTTPException(404, detail={"code": "not_found", "message": "Profile not found."})
            return {"model": model, "deleted": True}

        @router.get("/model-requests")
        async def model_requests(actor: str = Depends(admin_dependency)) -> dict[str, Any]:
            names = {w["id"]: w["name"] for w in await reader.workers(_since(30))}
            requests = await catalog.list_requests()
            labels = await reader.owner_labels([r.owner_user_id for r in requests])
            return {
                "requests": [
                    {
                        "model": r.model,
                        "owner_user_id": r.owner_user_id,
                        "owner_email": labels.get(r.owner_user_id),
                        "worker_id": r.worker_id,
                        "worker": names.get(r.worker_id, r.worker_id),
                        "provisional_vram_gb": r.provisional_vram_gb,
                        "created_at": iso(r.created_at),
                    }
                    for r in requests
                ]
            }

    @router.get("/benchmarks")
    async def benchmarks(
        model: Optional[str] = None, worker_id: Optional[str] = None, actor: str = Depends(admin_dependency)
    ) -> dict[str, Any]:
        return {"benchmarks": await reader.benchmarks(model, worker_id)}

    # -- allocations --

    if allocations is not None:

        @router.get("/allocations")
        async def list_allocations(actor: str = Depends(admin_dependency)) -> dict[str, Any]:
            workers = await reader.workers(_since(30))
            out = []
            for w in workers:
                rows = await allocations.list_for(w["id"])
                hardware = parse_hardware(w["id"], w["hardware"], w["owner_user_id"])
                out.append(
                    {
                        "worker_id": w["id"],
                        "name": w["name"],
                        "state": w["state"],
                        "owner_user_id": w["owner_user_id"],
                        "owner_email": w["owner_email"],
                        "vram_total_gb": hardware.total_gb,
                        "vram_free_gb": hardware.free_gb,
                        "reported_runtimes": sorted(_reported_runtimes(w)),
                        "allocations": [
                            {"model": a.model, "state": a.state, "requested_by": a.requested_by, "runtime": a.runtime}
                            for a in rows
                        ],
                        "announced": [
                            {
                                "model": m["model"],
                                "runtime": m["runtime"],
                                "fit_status": m.get("fit_status"),
                                "fit_reason": m.get("fit_reason"),
                                "required_vram_gb": m.get("required_vram_gb"),
                                "usable_vram_gb": m.get("usable_vram_gb"),
                                "gpu_residency": m.get("gpu_residency"),
                                "fit_checked_at": m.get("fit_checked_at"),
                            }
                            for m in w["models"]
                        ],
                    }
                )
            return {"workers": out, "runtimes": list(SUPPORTED_RUNTIMES)}

        @router.put("/workers/{worker_id}/allocation")
        async def set_allocation(
            worker_id: str, body: AllocationIn, request: Request, actor: str = Depends(admin_dependency)
        ) -> dict[str, Any]:
            worker_row = next((w for w in await reader.workers(_since(30)) if w["id"] == worker_id), None)
            reported = _reported_runtimes(worker_row) if worker_row is not None else frozenset()
            items = []
            chosen: dict[str, str] = {}
            for item in body.models:
                runtime = item.runtime.strip()
                if runtime and runtime not in SUPPORTED_RUNTIMES:
                    raise _bad_request("Unknown runtime.")
                if runtime and reported and runtime not in reported:
                    raise _bad_request("The worker does not report this runtime.")
                name = item.model.strip()
                if runtime:
                    chosen[name] = runtime
                items.append(AllocationItem(name, runtime or preferred_runtime(reported)))
            try:
                rows = await allocations.set_allocation(
                    worker_id,
                    items,
                    actor=actor,
                    actor_kind="admin",
                    origin_ip=origin(request),
                    runtimes=chosen,
                )
            except UnknownWorker:
                raise HTTPException(404, detail={"code": "not_found", "message": "Worker not found."}) from None
            except AllocationNotAllowed as exc:
                raise HTTPException(
                    409,
                    detail={
                        "code": "conflict",
                        "message": "The Catalog does not allow these models on this worker.",
                        "reason": "model_not_allowed",
                        "refusals": [
                            {"code": r.code, "model": r.model, "state": r.state, "reason": r.reason}
                            for r in exc.result.refusals
                        ],
                    },
                ) from None
            except AllocationRefused as exc:
                check = exc.check
                raise HTTPException(
                    409,
                    detail={
                        "code": "conflict",
                        "message": "The models do not fit in the VRAM of this worker.",
                        "reason": "allocation_refused",
                        "required_gb": check.required_gb,
                        "available_gb": check.available_gb,
                        "unknown_models": list(check.unknown),
                    },
                ) from None
            return {
                "worker_id": worker_id,
                "allocations": [
                    {"model": a.model, "state": a.state, "requested_by": a.requested_by, "runtime": a.runtime}
                    for a in rows
                ],
            }

    # -- quotas --

    if quota is not None:

        @router.get("/quotas")
        async def quotas(
            search: str = Query("", max_length=200),
            sort: str = "email",
            order: str = "asc",
            page: int = Query(1, ge=1),
            page_size: int = Query(DEFAULT_PAGE_SIZE, ge=1, le=MAX_PAGE_SIZE),
            actor: str = Depends(admin_dependency),
        ) -> dict[str, Any]:
            f = _usage_filter(search=search, sort=sort, order=order, page=page, page_size=page_size)
            now = datetime.now(timezone.utc)
            rows, total = await reader.identities_page(f, now)
            aliases = await reader.alias_groups()
            users = []
            for row in rows:
                windows, limits = quota_windows(row, quota.defaults, quota.zone, now)
                users.append(
                    {
                        "user_id": row["user_id"],
                        "email": row["email"],
                        "name": row["name"],
                        "first_seen_at": row["first_seen_at"],
                        "last_seen_at": row["last_seen_at"],
                        "windows": windows,
                        "limits": limits,
                        "override": row["override"],
                        "duplicates": aliases.get(row["user_id"], []),
                    }
                )
            return {
                "unit": "weighted_tokens",
                "timezone": str(quota.zone),
                "defaults": quota.defaults,
                "page": f.page,
                "page_size": f.page_size,
                "total": total,
                "sort": f.sort,
                "order": f.order,
                "users": users,
                "local_usage": await reader.local_usage(_since(30)),
            }

    # -- usage over time --

    @router.get("/usage/summary")
    async def usage_summary(
        days: int = Query(DEFAULT_DAYS, ge=1, le=MAX_DAYS),
        user_id: Optional[str] = Query(None, max_length=64),
        actor: str = Depends(admin_dependency),
    ) -> dict[str, Any]:
        f = _usage_filter(days=days, user_id=user_id)
        return {"days": days, "user_id": f.user_id, **await reader.usage_summary(f)}

    @router.get("/usage/series")
    async def usage_series(
        days: int = Query(DEFAULT_DAYS, ge=1, le=MAX_DAYS),
        user_id: Optional[str] = Query(None, max_length=64),
        actor: str = Depends(admin_dependency),
    ) -> dict[str, Any]:
        f = _usage_filter(days=days, user_id=user_id)
        return {"days": days, "user_id": f.user_id, "series": await reader.usage_series(f)}

    @router.get("/usage/by-model")
    async def usage_by_model(
        days: int = Query(DEFAULT_DAYS, ge=1, le=MAX_DAYS),
        user_id: Optional[str] = Query(None, max_length=64),
        actor: str = Depends(admin_dependency),
    ) -> dict[str, Any]:
        f = _usage_filter(days=days, user_id=user_id)
        return {"days": days, "user_id": f.user_id, "models": await reader.usage_by_model(f)}

    @router.get("/usage/top")
    async def usage_top(
        days: int = Query(DEFAULT_DAYS, ge=1, le=MAX_DAYS),
        user_id: Optional[str] = Query(None, max_length=64),
        limit: int = Query(DEFAULT_TOP, ge=1, le=MAX_TOP),
        actor: str = Depends(admin_dependency),
    ) -> dict[str, Any]:
        f = _usage_filter(days=days, user_id=user_id)
        return {"days": days, "user_id": f.user_id, "users": await reader.usage_top(f, limit)}

    @router.get("/usage/export")
    async def usage_export(
        request: Request,
        days: int = Query(DEFAULT_DAYS, ge=1, le=MAX_DAYS),
        user_id: Optional[str] = Query(None, max_length=64),
        search: str = Query("", max_length=200),
        sort: str = "email",
        order: str = "asc",
        actor: str = Depends(admin_dependency),
    ) -> Response:
        f = _usage_filter(days=days, user_id=user_id, search=search, sort=sort, order=order)
        rows = await reader.usage_export(f)
        lines = build_export_rows(rows)
        await audit_sink(
            AuditEvent(
                actor,
                "usage.export",
                f.user_id or "all",
                origin(request),
                "success",
                {"days": f.days, "search": f.search, "user_id": f.user_id, "sort": f.sort, "order": f.order, "rows": len(rows)},
            )
        )
        headers = {
            "content-disposition": f'attachment; filename="usage-{f.days}d.csv"',
            "cache-control": "no-store",
            "x-pleiades-truncated": "true" if len(rows) >= MAX_EXPORT_ROWS else "false",
        }
        return Response("".join(lines), media_type="text/csv; charset=utf-8", headers=headers)

    # -- Auto --

    @router.get("/auto")
    async def auto(days: int = Query(DEFAULT_DAYS, ge=1, le=MAX_DAYS), actor: str = Depends(admin_dependency)) -> dict[str, Any]:
        rows = await reader.auto_choices(_since(days))
        by_tier: dict[int, int] = {tier: 0 for tier in range(1, 5)}
        by_model: dict[str, int] = {}
        downgraded = 0
        for row in rows:
            by_tier[row["tier"]] = by_tier.get(row["tier"], 0) + row["count"]
            by_model[row["model"]] = by_model.get(row["model"], 0) + row["count"]
            if row["downgraded"]:
                downgraded += row["count"]
        return {
            "days": days,
            "total": sum(by_tier.values()),
            "downgraded": downgraded,
            "by_tier": [{"tier": t, "count": c} for t, c in sorted(by_tier.items())],
            "by_model": [{"model": m, "count": c} for m, c in sorted(by_model.items(), key=lambda kv: (-kv[1], kv[0]))],
            "choices": rows,
        }

    # -- audit --

    @router.get("/audit")
    async def audit(
        actor_filter: Optional[str] = Query(None, alias="actor", max_length=254),
        action: Optional[str] = Query(None, max_length=200),
        since: Optional[datetime] = None,
        until: Optional[datetime] = None,
        limit: int = Query(100, ge=1, le=MAX_AUDIT_LIMIT),
        actor: str = Depends(admin_dependency),
    ) -> dict[str, Any]:
        if audit_log is None:
            return {"available": False, "records": []}
        records = await audit_log.query(actor=actor_filter, action=action, since=since, until=until, limit=limit)
        out = []
        for record in records:
            row = asdict(record)
            row["at"] = iso(record.at)
            out.append(row)
        return {"available": True, "records": out}

    return router
