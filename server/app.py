"""Entry point: the gateway app served on three listeners (client, worker, admin).

One process, one FastAPI app, three uvicorn servers. ``PortRoutingMiddleware``
classifies each request by the local port of the listener that accepted the
connection (``scope["server"]``), never by a header, and answers 404 when the
route does not belong to that listener.

The classification and the middleware do not import the gateway, so they can be
tested alone. The gateway app is imported only by ``load_gateway_app``.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import os
import signal
from typing import Any, Callable, Iterator, Optional, Sequence

from server.admin.reader import PanelReader, PostgresPanelReader
from server.admin.overview_routes import build_router as build_overview_router
from server.admin.routes import build_router as build_panel_router
from server.admin.worker_detail import WorkerDetailService
from server.admin.worker_detail import build_router as build_worker_detail_router
from server.admin.worker_safety_events import SafetyEventsService
from server.admin.worker_safety_events import build_router as build_safety_events_router
from server.admin.user_detail import user_detail
from server.admin.routes import gateway_upstreams
from server.audit import AuditSink, PostgresAuditLog, log_sink
from server.auth.custom_auth import IpNetwork, parse_addresses
from server.auth.ip_allowlist import AdminIpList, IpRestrictionMiddleware, build_router
from server.auth.sso import PasswordLoginBlockMiddleware, SsoConfig, SsoService, litellm_session_issuer
from server.auth.sso import build_router as build_sso_router
from server.branding import apply_branding
from server.config import ADMIN, CLIENT, WORKER, GatewayConfig
from server.contract import ContractRoutesMiddleware
from server.errors import CHAT_PATHS, install_error_handlers
from server.governance.allocation import AllocationService, PostgresAllocationStore, PostgresHardwareDirectory
from server.governance.catalog import CatalogService, PostgresCatalogStore
from server.governance.fit import FitService, PostgresFitStore
from server.governance.model_catalog import (
    ModelCatalog,
    ModelReadyMiddleware,
    ModelsRouteMiddleware,
    PostgresWorkerDirectory,
    gateway_router_updater,
)
from server.identity.records import IdentityRecorder, IdentityStore, PostgresIdentityStore
from server.identity.revocation import KeyRevocationMiddleware
from server.observability.metrics import MetricsSource, PostgresMetricsSource
from server.observability.metrics import build_router as build_metrics_router
from server.privacy.content_logging import ContentLoggingBannerMiddleware, apply_content_logging
from server.privacy.log_filter import install_log_redaction
from server.privacy.retention import PayloadPurger, payload_ttl_hours
from server.provider.auto import AutoSettings
from server.provider.auto_router import (
    AutoRouter,
    PostgresDecisionStore,
    PostgresLoadProbe,
    set_active_auto,
)
from server.backends.dispatcher import (
    BackendDispatcher,
    DispatcherSettings,
    PostgresModelLocator,
    catalog_max_input_tokens,
    set_active_dispatcher,
)
from server.backends.registry import BackendRegistry, PostgresBackendStore
from server.backends.routes import BackendAdminService
from server.backends.transcribe import TranscriptionRouteMiddleware
from server.backends.routes import build_admin_router as build_backend_admin_router
from server.backends.sync import BackendSync, PostgresBackendModelStore, alias_deny
from server.provider.broker import JobBroker, job_timeout_seconds, set_active_broker
from server.quotas.admission import (
    AdmissionService,
    low_priority_wait_seconds,
    over_quota_mode,
    set_active_admission,
)
from server.quotas.admin import build_router as build_quota_admin_router
from server.quotas.ledger import PostgresUsageStore, UsageLedger
from server.quotas.limits import OverrideStore, PostgresOverrideStore, QuotaRouteMiddleware, QuotaService
from server.quotas.meter import PostgresWorkerOwners, UsageMeter, set_active_meter
from server.quotas.reservation_sweep import ReservationSweeper
from server.quotas.reservations import PostgresReservationStore
from server.scheduler.queue import PostgresJobQueue, lease_seconds
from server.workers.hub import (
    PostgresWorkerStateStore,
    WorkerHub,
    auto_update_enabled_from_env,
    catalog_announcer,
    catalog_policy_provider,
    heartbeat_seconds,
    update_bound_seconds_from_env,
    update_check_seconds_from_env,
)
from server.workers.agent_update import AgentUpdateService, BundleManifestVersion, PostgresUpdateAttemptStore
from server.workers.agent_update_routes import build_router as build_agent_update_router
from server.workers.hub import build_router as build_hub_router
from server.workers.benchmarks import BenchmarkStore, PostgresBenchmarkStore, benchmark_recorder
from server.workers.benchmarks import build_router as build_benchmarks_router
from server.workers.install import DEFAULT_BUNDLES_DIR
from server.workers.install import build_router as build_install_router
from server.workers.hf_artifacts import HfResolver, PostgresArtifactStore
from server.workers.model_push_routes import build_router as build_model_push_router
from server.workers.model_operations import PostgresModelOperationStore
from server.workers.model_push import ModelPushService, PushSettings
from server.workers.model_registry import OverheadConfig, RegistryReader, RegistrySettings
from server.workers.runtime_installers import ReleaseChecker
from server.workers.pause_routes import PauseService
from server.workers.pause_routes import build_admin_router as build_pause_admin_router
from server.workers.pause_routes import build_worker_router as build_pause_worker_router
from server.workers.personal import PersonalCodeMiddleware
from server.workers.personal import build_router as build_personal_router
from server.workers.registry import WorkerRegistry
from server.workers.safety import PostgresSafetyEventStore, SafetyConfig
from server.workers.registry import build_router as build_workers_router
from server.workers.scope import PostgresScopeStore, ScopeService
from server.workers.scope import build_admin_router as build_scope_admin_router
from server.workers.scope import build_worker_router as build_scope_worker_router
from server.workers.worker_settings import WorkerSettingsService
from server.workers.worker_settings import build_router as build_worker_settings_router

logger = logging.getLogger(__name__)

HEALTH = "health"

# Exact (method, path) pairs served on the client listener.
CLIENT_ROUTES: frozenset[tuple[str, str]] = frozenset(
    {
        ("POST", "/v1/chat/completions"),
        ("POST", "/chat/completions"),
        ("POST", "/v1/audio/transcriptions"),
        ("GET", "/v1/models"),
        ("GET", "/models"),
        ("GET", "/v1/app-version"),
        ("GET", "/v1/pleiades/quota"),
        ("POST", "/v1/pleiades/key-revocations"),
        ("POST", "/v1/pleiades/workers/registration-code"),
    }
)
CLIENT_PATHS: frozenset[str] = frozenset(path for _, path in CLIENT_ROUTES)
WORKER_PREFIX = "/pleiades/worker/"
WORKER_FILE_PATHS: frozenset[str] = frozenset({"/platform-ca.crt", "/trust-bundle.pem", "/install.sh", "/install.ps1", "/worker-bundles/manifest.json", "/runtime-installers/ollama/manifest.json"})
WORKER_FILE_PREFIX = "/worker-bundles/"
RUNTIME_INSTALLER_PREFIX = "/runtime-installers/ollama/"
HEALTH_PATH = "/health"


def route_class(path: str, method: str) -> str:
    """Return ``client``, ``worker``, ``admin`` or ``health`` for a request.

    Anything not listed explicitly is ``admin``, so a route added by the
    upstream gateway is never exposed on the client or worker listener.
    The path is matched exactly as received, with no normalization.
    """
    method = method.upper()
    if path == HEALTH_PATH and method in ("GET", "HEAD"):
        return HEALTH
    if path.startswith(WORKER_PREFIX) and len(path) > len(WORKER_PREFIX):
        return WORKER
    if path in WORKER_FILE_PATHS and method in ("GET", "HEAD"):
        return WORKER
    if path.startswith(WORKER_FILE_PREFIX) and len(path) > len(WORKER_FILE_PREFIX) and method in ("GET", "HEAD"):
        return WORKER
    if path.startswith(RUNTIME_INSTALLER_PREFIX) and len(path) > len(RUNTIME_INSTALLER_PREFIX) and method in ("GET", "HEAD"):
        return WORKER
    if (method, path) in CLIENT_ROUTES:
        return CLIENT
    if method == "HEAD" and ("GET", path) in CLIENT_ROUTES:
        return CLIENT
    # CORS preflight for the client API.
    if method == "OPTIONS" and path in CLIENT_PATHS:
        return CLIENT
    return ADMIN


def listener_of(scope: dict, port_to_listener: dict[int, str]) -> Optional[str]:
    """Name of the listener that accepted the connection, from its local port."""
    server = scope.get("server")
    if not server or len(server) < 2 or not isinstance(server[1], int):
        return None
    return port_to_listener.get(server[1])


def allowed_on(listener: Optional[str], klass: str) -> bool:
    """Whether a route class may be served on a listener. Unknown listeners serve nothing but health."""
    if klass == HEALTH:
        return True
    return listener is not None and klass == listener


def _not_found_body(path: str) -> bytes:
    message = "Not found."
    if path in CHAT_PATHS:
        body: dict[str, Any] = {"error": {"message": message, "type": "invalid_request_error", "code": "not_found"}}
    else:
        body = {"error": "not_found", "message": message, "details": {}}
    return json.dumps(body).encode("utf-8")


class PortRoutingMiddleware:
    """Pure ASGI middleware: 404 when a route does not belong to the listener."""

    def __init__(self, app: Any, port_to_listener: dict[int, str]) -> None:
        self.app = app
        self.port_to_listener = dict(port_to_listener)

    async def __call__(self, scope: dict, receive: Callable, send: Callable) -> None:
        scope_type = scope["type"]
        if scope_type not in ("http", "websocket"):
            await self.app(scope, receive, send)
            return
        method = scope.get("method", "GET") if scope_type == "http" else "GET"
        path = scope.get("path", "")
        klass = route_class(path, method)
        if allowed_on(listener_of(scope, self.port_to_listener), klass):
            await self.app(scope, receive, send)
            return
        if scope_type == "websocket":
            await send({"type": "websocket.close", "code": 1008})
            return
        body = _not_found_body(path)
        await send(
            {
                "type": "http.response.start",
                "status": 404,
                "headers": [
                    (b"content-type", b"application/json"),
                    (b"content-length", str(len(body)).encode("ascii")),
                ],
            }
        )
        await send({"type": "http.response.body", "body": body})


def install_pleiades(
    app: Any,
    config: GatewayConfig,
    *,
    admin_list: Optional[AdminIpList] = None,
    worker_ranges: Sequence[IpNetwork] = (),
    sso: Optional[SsoService] = None,
    models: Optional[ModelCatalog] = None,
    authenticate: Optional[Any] = None,
    workers: Optional[WorkerRegistry] = None,
    hub: Optional[WorkerHub] = None,
    benchmarks: Optional[BenchmarkStore] = None,
    quota: Optional[QuotaService] = None,
    allocations: Optional[AllocationService] = None,
    overrides: Optional[OverrideStore] = None,
    metrics: Optional[MetricsSource] = None,
    panel_reader: Optional[PanelReader] = None,
    catalog: Optional[CatalogService] = None,
    fit: Optional[FitService] = None,
    audit: AuditSink = log_sink,
    install_router: Optional[Any] = None,
    revocation: Optional[dict[str, Any]] = None,
    identities: Optional[IdentityStore] = None,
    model_registry: Optional[RegistryReader] = None,
    registry_overhead: Optional[OverheadConfig] = None,
    push_service: Optional[ModelPushService] = None,
    agent_updates: Optional[AgentUpdateService] = None,
    worker_detail: Optional[WorkerDetailService] = None,
    worker_settings: Optional[WorkerSettingsService] = None,
    pause_service: Optional[PauseService] = None,
    scope_service: Optional[ScopeService] = None,
    backend_service: Optional[BackendAdminService] = None,
) -> Any:
    """Attach the Pleiades middlewares to the gateway app. Call before the app starts.

    ``revocation`` holds ``cache``, ``service_key`` and ``allowed_addresses`` of the key revocation route.
    """
    apply_branding(app)
    if revocation is not None:
        app.add_middleware(KeyRevocationMiddleware, **revocation)
    # Added first, so it runs inside the port routing: /v1/app-version is 404 off the client port.
    app.add_middleware(ContractRoutesMiddleware)
    app.add_middleware(ContentLoggingBannerMiddleware)
    if models is not None:
        # A model announced a moment ago must be in the router when the request names it.
        app.add_middleware(ModelReadyMiddleware, catalog=models)
    if models is not None and authenticate is not None:
        # The per-user model list (Auto first, own GPU, multiplier) replaces the gateway list.
        app.add_middleware(ModelsRouteMiddleware, catalog=models, authenticate=authenticate)
    if quota is not None and authenticate is not None:
        app.add_middleware(QuotaRouteMiddleware, quota=quota, authenticate=authenticate)
    if authenticate is not None:
        # Added after the gateway app is built, so it runs ahead of the gateway route of the same path.
        app.add_middleware(TranscriptionRouteMiddleware, authenticate=authenticate)
    if workers is not None and authenticate is not None:
        # A person with a key issues the registration code of their own GPU.
        app.add_middleware(
            PersonalCodeMiddleware, registry=workers, authenticate=authenticate, audit=audit, identities=identities
        )
    # Panel sign-in is by SSO only: the gateway password routes answer 404.
    app.add_middleware(PasswordLoginBlockMiddleware, sso_enabled=sso is not None)
    if admin_list is not None or worker_ranges:
        # Inside the port routing, so a route on the wrong listener is still a 404.
        app.add_middleware(
            IpRestrictionMiddleware,
            port_to_listener=config.port_to_listener,
            admin_list=admin_list,
            worker_ranges=tuple(worker_ranges),
        )
    app.add_middleware(PortRoutingMiddleware, port_to_listener=config.port_to_listener)
    install_error_handlers(app)
    if admin_list is not None:
        app.include_router(build_router(admin_list, audit=audit))
    if sso is not None:
        app.include_router(build_sso_router(sso))
    if workers is not None:
        app.include_router(build_workers_router(workers, audit=audit, identities=identities))
    if workers is not None:
        app.include_router(
            build_personal_router(
                workers, allocations, audit=audit, on_change=models.sync if models else None, fit=fit
            )
        )
    if workers is not None:
        app.include_router(install_router if install_router is not None else build_install_router())
    if hub is not None:
        app.include_router(build_hub_router(hub))
    if workers is not None and benchmarks is not None:
        app.include_router(build_benchmarks_router(workers, benchmarks, hub, audit=audit))
    if quota is not None and overrides is not None:
        detail = None
        if panel_reader is not None:
            reader_for_detail = panel_reader

            async def read_detail(user_id: str) -> Optional[dict[str, Any]]:
                return await user_detail(
                    user_id,
                    reader=reader_for_detail,
                    defaults=quota.defaults,
                    zone=quota.zone,
                    audit_log=audit if hasattr(audit, "query") else None,
                )

            detail = read_detail

        app.include_router(build_quota_admin_router(quota, overrides, audit=audit, detail=detail))
    if metrics is not None:
        app.include_router(build_metrics_router(metrics))
    if panel_reader is not None:
        app.include_router(
            build_panel_router(
                reader=panel_reader,
                catalog=catalog,
                allocations=allocations,
                quota=quota,
                audit_log=audit if hasattr(audit, "query") else None,
                hub=hub,
                upstreams=gateway_upstreams,
                audit_sink=audit,
                agent_updates=agent_updates,
                active_pushes=push_service.active_pushes if push_service is not None else None,
            )
        )
    if panel_reader is not None and hasattr(panel_reader, "overview_workers"):
        app.include_router(build_overview_router(panel_reader))
    if model_registry is not None and panel_reader is not None:
        app.include_router(build_model_push_router(model_registry, registry_overhead, service=push_service))
    if agent_updates is not None and panel_reader is not None:
        app.include_router(build_agent_update_router(agent_updates))
    if worker_detail is not None:
        app.include_router(build_worker_detail_router(worker_detail))
    if panel_reader is not None:
        app.include_router(build_safety_events_router(SafetyEventsService(panel_reader)))
    if worker_settings is not None:
        app.include_router(build_worker_settings_router(worker_settings))
    if pause_service is not None:
        app.include_router(build_pause_admin_router(pause_service))
        if workers is not None:
            app.include_router(build_pause_worker_router(workers, pause_service))
    if scope_service is not None:
        app.include_router(build_scope_admin_router(scope_service))
        if workers is not None:
            app.include_router(build_scope_worker_router(workers, scope_service))
    if backend_service is not None:
        app.include_router(build_backend_admin_router(backend_service))
    return app


def load_gateway_app() -> Any:
    """Import the gateway FastAPI app (the internal package is still named ``litellm``)."""
    from litellm.proxy.proxy_server import app  # noqa: PLC0415

    return app


class SharedLifespanState:
    """Pure ASGI wrapper that gives every listener the state published by the one lifespan.

    Only the first listener runs the app lifespan, and the gateway publishes its database in the
    lifespan state. Uvicorn copies that state per listener into each request scope, so the other
    listeners would see an empty state. This wrapper keeps the dict the lifespan fills and merges it
    into the scope of requests that arrive on the listeners without a lifespan.
    """

    def __init__(self, app: Any) -> None:
        self.app = app
        self._published: Optional[dict[str, Any]] = None

    async def __call__(self, scope: dict, receive: Callable, send: Callable) -> None:
        if scope["type"] == "lifespan":
            state = scope.get("state")
            if isinstance(state, dict):
                self._published = state
        elif self._published and isinstance(scope.get("state"), dict):
            for key, value in self._published.items():
                scope["state"].setdefault(key, value)
        await self.app(scope, receive, send)

    def __getattr__(self, name: str) -> Any:
        return getattr(self.app, name)


def build_servers(app: Any, config: GatewayConfig) -> dict[str, Any]:
    """One uvicorn server per listener. Forwarded headers are trusted only from the proxy address."""
    import uvicorn  # noqa: PLC0415

    app = SharedLifespanState(app)

    class _Server(uvicorn.Server):
        @contextlib.contextmanager
        def capture_signals(self) -> Iterator[None]:
            # Signals are handled once for all three servers in ``main``.
            yield

    servers = {}
    for index, (name, (host, port)) in enumerate(config.listeners.items()):
        servers[name] = _Server(
            uvicorn.Config(
                app,
                host=host,
                port=port,
                # The three servers share one app. Its startup and shutdown (database
                # connection, scheduler) must run once, so only the first one runs them.
                lifespan="on" if index == 0 else "off",
                proxy_headers=True,
                forwarded_allow_ips=config.trusted_proxy,
                access_log=False,
            )
        )
    return servers


async def serve(app: Any, config: GatewayConfig, background: Sequence[Callable[[], Any]] = ()) -> None:
    servers = build_servers(app, config)
    tasks = [asyncio.ensure_future(factory()) for factory in background]

    def stop(*_: Any) -> None:
        for server in servers.values():
            if server.should_exit:
                server.force_exit = True
            server.should_exit = True

    for sig in (signal.SIGINT, signal.SIGTERM):
        with contextlib.suppress(ValueError, OSError):
            signal.signal(sig, stop)
    logger.info("listeners: %s", {name: port for name, (_, port) in config.listeners.items()})
    try:
        await asyncio.gather(*(server.serve() for server in servers.values()))
    finally:
        for task in tasks:
            task.cancel()


def main() -> None:
    # Before the gateway loads, so its log records are redacted from the first line.
    install_log_redaction()
    if apply_content_logging():
        logger.warning("content logging is ON: prompts and responses are stored in the spend logs")
    config = GatewayConfig.from_env()
    sso_config = SsoConfig.from_env()
    if sso_config is None:
        logger.warning("PLEIADES_SSO_ISSUER is not set: the panel has no sign-in")
    models: Optional[ModelCatalog] = None
    authenticate = None
    hub: Optional[WorkerHub] = None
    benchmarks: Optional[BenchmarkStore] = None
    quota: Optional[QuotaService] = None
    allocations: Optional[AllocationService] = None
    overrides: Optional[OverrideStore] = None
    metrics: Optional[MetricsSource] = None
    panel_reader: Optional[PanelReader] = None
    catalog_service: Optional[CatalogService] = None
    fit_service: Optional[FitService] = None
    audit: AuditSink = log_sink
    background: list[Callable[[], Any]] = []
    revocation: Optional[dict[str, Any]] = None
    identities: Optional[IdentityStore] = None
    workers = WorkerRegistry.from_env()
    registry_settings = RegistrySettings.from_env()  # refuses to start with an invalid mirror host
    safety_config = SafetyConfig.from_env()  # refuses to start with a safety setting out of range
    registry_reader = RegistryReader.from_settings(registry_settings)
    push_service: Optional[ModelPushService] = None
    agent_updates: Optional[AgentUpdateService] = None
    worker_detail: Optional[WorkerDetailService] = None
    worker_settings: Optional[WorkerSettingsService] = None
    pause_service: Optional[PauseService] = None
    scope_service: Optional[ScopeService] = None
    backend_service: Optional[BackendAdminService] = None
    database_url = os.environ.get("DATABASE_URL")
    if database_url:
        from server.auth.custom_auth import build_authenticator, install_authenticator  # noqa: PLC0415

        audit = PostgresAuditLog(database_url)
        identities = PostgresIdentityStore(database_url)
        catalog_service = CatalogService(PostgresCatalogStore(database_url), audit)
        models = ModelCatalog(
            catalog_service,
            PostgresWorkerDirectory(database_url, int(os.environ.get("PLEIADES_HEARTBEAT_SECONDS") or 15)),
            router_updater=gateway_router_updater(),
        )
        authenticator = build_authenticator(config=config)
        # One authenticator, so the chat routes (custom_auth) and the revocation route share one Key_Cache.
        install_authenticator(authenticator)
        authenticator.on_identity = IdentityRecorder(identities)
        authenticate = authenticator.authenticate
        if authenticator.key_cache is not None:
            revocation = {
                "cache": authenticator.key_cache,
                "service_key": authenticator.service_key,
                "allowed_addresses": authenticator.allowed_addresses,
            }
        interval = heartbeat_seconds()
        benchmarks = PostgresBenchmarkStore(database_url)
        artifact_store = PostgresArtifactStore(database_url)  # approved Hugging Face GGUF revisions, hashes and sizes
        allocations = AllocationService(
            catalog_service, PostgresHardwareDirectory(database_url), PostgresAllocationStore(database_url), audit,
            artifacts=artifact_store,
        )

        async def allocation_body(worker: Any) -> dict[str, Any]:
            return await allocations.worker_body(worker.id)

        worker_store = PostgresWorkerStateStore(database_url)
        hub = WorkerHub(
            workers,
            worker_store,
            heartbeat_interval=interval,
            policy_provider=catalog_policy_provider(
                catalog_service,
                registry_mirror=registry_settings.mirror,
                auto_update_enabled=auto_update_enabled_from_env(),
                update_check_seconds=update_check_seconds_from_env(),
                update_bound_seconds=update_bound_seconds_from_env(),
                safety=safety_config.policy_object(),
            ),
            safety_events=PostgresSafetyEventStore(database_url),
            on_announce=catalog_announcer(catalog_service, PostgresWorkerOwners(database_url)),
            on_change=models.sync,
            on_benchmark=benchmark_recorder(benchmarks),
            allocation_provider=allocation_body,
            audit=audit,
            fit=FitService(PostgresFitStore(database_url), catalog_service, PostgresHardwareDirectory(database_url)),
        )
        push_service = ModelPushService(
            worker_store,
            PostgresModelOperationStore(database_url),
            hub,
            registry_reader,
            catalog_service,
            allocations,
            overhead=registry_settings.overhead,
            settings=PushSettings.from_env(),
            audit=audit,
            hf=HfResolver(token=(os.environ.get("PLEIADES_HF_TOKEN") or "").strip() or None),
            artifacts=artifact_store,
        )
        hub.attach_model_operations(push_service)
        agent_updates = AgentUpdateService(
            PostgresUpdateAttemptStore(database_url),
            BundleManifestVersion(os.environ.get("PLEIADES_WORKER_BUNDLES_DIR") or DEFAULT_BUNDLES_DIR),
            fleet_enabled=auto_update_enabled_from_env(),
            audit=audit,
        )
        hub.attach_agent_updates(agent_updates)
        worker_settings = WorkerSettingsService(worker_store, push_service, workers.revoke, hub.drop_worker, audit=audit)
        pause_service = PauseService(worker_store, hub.pause_changed, audit=audit)
        scope_service = ScopeService(PostgresScopeStore(database_url), worker_store, hub.rotate_token, audit=audit)
        allocations.add_listener(hub.send_allocation)
        catalog_service.add_listener(lambda _model: hub.broadcast_policy())
        fit_service = FitService(PostgresFitStore(database_url), catalog_service, PostgresHardwareDirectory(database_url))
        catalog_service.add_listener(fit_service.on_model_changed)
        allocations.add_listener(fit_service.on_allocation_changed)
        queue = PostgresJobQueue(database_url, lease_seconds=lease_seconds())
        broker = JobBroker(queue, hub, job_timeout=job_timeout_seconds(), audit=audit)
        set_active_broker(broker)
        ledger = UsageLedger(PostgresUsageStore(database_url))
        overrides = PostgresOverrideStore(database_url)
        quota = QuotaService(ledger, overrides)
        async def idle_hardware(model: str) -> bool:
            return await queue.idle_hardware(model, {w: hub.capacity(w) for w in hub.connected()})

        reservations = PostgresReservationStore(database_url)
        set_active_admission(
            AdmissionService(
                quota,
                ledger,
                idle_hardware,
                reservations,
                catalog_service.multiplier_of,
                mode=over_quota_mode(),
                wait_seconds=low_priority_wait_seconds(),
            )
        )
        set_active_meter(
            UsageMeter(
                ledger,
                catalog_service.multiplier_of,
                PostgresWorkerOwners(database_url),
                reservations=reservations,
            )
        )
        backend_registry = BackendRegistry(PostgresBackendStore(database_url))
        backend_models = PostgresBackendModelStore(database_url)
        backend_dispatcher = BackendDispatcher(
            backend_registry,
            PostgresModelLocator(database_url),
            settings=DispatcherSettings.from_env(),
            max_input_tokens_of=catalog_max_input_tokens(catalog_service),
        )
        set_active_dispatcher(backend_dispatcher)
        models.attach_backends(backend_dispatcher)
        background.append(backend_dispatcher.run)
        backend_sync = BackendSync(backend_registry, backend_models, catalog_service, deny=alias_deny())
        background.append(backend_sync.run_loop)
        backend_service = BackendAdminService(
            backend_registry, backend_models, backend_sync, catalog_service, backend_dispatcher, audit=audit
        )
        set_active_auto(
            AutoRouter(
                models,
                catalog_service,
                PostgresLoadProbe(database_url),
                PostgresDecisionStore(database_url),
                AutoSettings.from_env(),
                backends=backend_dispatcher,
            )
        )
        metrics = PostgresMetricsSource(database_url)
        panel_reader = PostgresPanelReader(database_url)
        worker_detail = WorkerDetailService(panel_reader, allocations, push_service, hub, agent_updates)
        purger = PayloadPurger(database_url, payload_ttl_hours())
        background.extend((broker.run, queue.run, purger.run, ReservationSweeper(reservations).run))
    install_router = build_install_router()
    if os.environ.get("PLEIADES_OLLAMA_RELEASE_CHECK", "true").strip().lower() != "false":
        # Same store instance as the routes that serve it.
        checker = ReleaseChecker(install_router.runtime_store, None, audit)
        background.append(checker.run)
    app = install_pleiades(
        load_gateway_app(),
        config,
        admin_list=AdminIpList.from_env(),
        worker_ranges=parse_addresses(os.environ.get("PLEIADES_WORKER_ALLOWED_RANGES")),
        sso=SsoService(sso_config, litellm_session_issuer, audit=audit) if sso_config else None,
        models=models,
        authenticate=authenticate,
        workers=workers,
        hub=hub,
        benchmarks=benchmarks,
        quota=quota,
        allocations=allocations,
        overrides=overrides,
        metrics=metrics,
        panel_reader=panel_reader,
        catalog=catalog_service,
        fit=fit_service,
        audit=audit,
        install_router=install_router,
        revocation=revocation,
        identities=identities,
        model_registry=registry_reader,
        registry_overhead=registry_settings.overhead,
        push_service=push_service,
        agent_updates=agent_updates,
        worker_detail=worker_detail,
        worker_settings=worker_settings,
        pause_service=pause_service,
        scope_service=scope_service,
        backend_service=backend_service,
    )
    install_log_redaction()  # again: the gateway may have added handlers while loading
    if models is not None:
        background.append(models.run)
    if hub is not None:
        background.append(hub.run)
    asyncio.run(serve(app, config, background))


if __name__ == "__main__":
    main()
