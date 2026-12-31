"""Model catalog sync and the ``/v1/models`` list.

``ModelCatalog`` joins the model policy (``CatalogService``) with the workers that announce
models (``WorkerDirectory``) and answers two questions:

* which models does the cluster offer? A model is offered when its state is ``available`` and
  at least one healthy, secure worker that serves the cluster announces it. A worker in ``private`` sharing serves only its owner.
* what does one user see in ``GET /v1/models``? The Auto model first, then the cluster models
  the user may use, then the user's own ``minha-gpu/<model>`` entries. Each item carries ``pleiades.multiplier``.

``sync()`` also pushes the offered models to the gateway router as ``pleiades/<model>``
entries. Entries of the router that Pleiades did not create (external providers added in the
panel) are kept. Nothing is cached between requests, so a state change or a worker going
down applies to the next request.

Choices where the specification is silent:

* ``minha-gpu/<model>`` is listed for the worker owner when the model state is ``available``
  or ``local_only``. A model that is pending approval, unavailable or blocked is not listed.
* A model without a profile has multiplier 1. ``minha-gpu`` models have multiplier 0 and the
  Auto model has multiplier 1.

The module does not import the gateway, so it can be tested alone.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time
from dataclasses import dataclass
from datetime import datetime, timezone
from typing import Any, Awaitable, Callable, Iterable, Mapping, Optional, Protocol, Sequence

from server.governance.catalog import CatalogService, ModelState
from server.workers.pause import is_serving

logger = logging.getLogger(__name__)

AUTO_MODEL = "auto"
OWN_GPU_PREFIX = "minha-gpu/"
ROUTER_PROVIDER_PREFIX = "pleiades/"
KEEPALIVE_SECONDS = 15
PRIVATE = "private"
SHARED = "shared"
# Marks the router entries created here, so a sync replaces only its own entries.
ROUTER_MARK = "pleiades_managed"
# State a model needs to be listed as ``minha-gpu/<model>``.
OWN_GPU_STATES = frozenset({ModelState.AVAILABLE, ModelState.LOCAL_ONLY})
DEFAULT_MULTIPLIER = 1.0
OWN_GPU_MULTIPLIER = 0.0
AUTO_MULTIPLIER = 1.0
MISS_SYNC_INTERVAL = 0.5
# Chat routes whose ``model`` must be in the router before the gateway looks it up.
MODEL_REQUEST_PATHS = frozenset(
    {"/v1/chat/completions", "/chat/completions", "/v1/completions", "/completions", "/v1/responses", "/responses"}
)
MAX_BUFFERED_BODY = 8 * 1024 * 1024


def serves_cluster(sharing: Optional[str]) -> bool:
    """Allow-list: only ``shared`` serves the cluster. ``private``, ``None`` and any unknown value do not."""
    return sharing == SHARED


@dataclass(frozen=True)
class WorkerOffer:
    """One model announced by one worker, with the worker health and security."""

    worker_id: str
    model: str
    runtime: str
    healthy: bool
    secure: bool
    # The owner of a personal worker is its User_Id. A worker without one has no owner.
    owner_user_id: Optional[str] = None
    sharing: str = SHARED

    @property
    def usable(self) -> bool:
        return self.healthy and self.secure

    @property
    def serves_cluster(self) -> bool:
        """A private worker serves its owner only, so a private worker without ``owner_user_id`` serves nobody."""
        return serves_cluster(self.sharing)


class WorkerDirectory(Protocol):
    async def offers(self) -> list[WorkerOffer]: ...


class MemoryWorkerDirectory:
    """In-process directory, for tests and for a gateway without a worker table."""

    def __init__(self, offers: Iterable[WorkerOffer] = ()) -> None:
        self._offers = list(offers)

    def set_offers(self, offers: Iterable[WorkerOffer]) -> None:
        self._offers = list(offers)

    async def offers(self) -> list[WorkerOffer]:
        return list(self._offers)


def _runtime_secure(security: Mapping[str, Any], runtime: str, warn_only: bool) -> bool:
    """A runtime is secure when its check passed, or when the worker is in warn-only mode.

    ``security`` is ``{"runtimes": {"<runtime>": {"ok": true}}}``. A missing report is not secure.
    """
    if warn_only:
        return True
    report = (security.get("runtimes") or {}).get(runtime)
    return isinstance(report, Mapping) and report.get("ok") is True


class PostgresWorkerDirectory:
    """Reads ``pleiades.workers`` and ``pleiades.worker_models``.

    The ``workers`` table is created by the worker registration task. Until then the directory
    is empty. A worker is healthy when its state is ``online`` and its last heartbeat is newer
    than three heartbeat intervals.
    """

    def __init__(self, database_url: str, heartbeat_seconds: int = 15) -> None:
        from sqlalchemy import create_engine  # noqa: PLC0415

        from server.database import sqlalchemy_url  # noqa: PLC0415

        self._engine = create_engine(sqlalchemy_url(database_url), pool_pre_ping=True, pool_size=1, max_overflow=0)
        self._heartbeat_seconds = max(1, int(heartbeat_seconds))

    async def offers(self) -> list[WorkerOffer]:
        return await asyncio.to_thread(self._offers)

    def _offers(self) -> list[WorkerOffer]:
        from sqlalchemy import text  # noqa: PLC0415

        now = datetime.now(timezone.utc)
        with self._engine.connect() as conn:
            if conn.execute(text("SELECT to_regclass('pleiades.workers')")).scalar() is None:
                return []
            rows = conn.execute(
                text(
                    "SELECT w.id::text AS id, w.state, w.paused_until, w.last_heartbeat_at, w.security, w.mode, w.owner_user_id::text AS owner_user_id, "
                    "w.sharing, m.model, m.runtime FROM pleiades.workers w "
                    "JOIN pleiades.worker_models m ON m.worker_id = w.id::text"
                )
            ).all()
        limit = 3 * self._heartbeat_seconds
        result: list[WorkerOffer] = []
        for row in rows:
            security = row.security if isinstance(row.security, Mapping) else json.loads(row.security or "{}")
            beat = row.last_heartbeat_at
            healthy = (
                is_serving(row.state, row.paused_until, now) and beat is not None and (now - beat).total_seconds() <= limit
            )
            result.append(
                WorkerOffer(
                    worker_id=row.id,
                    model=row.model,
                    runtime=row.runtime,
                    healthy=healthy,
                    secure=_runtime_secure(security, row.runtime, (row.mode or "") == "warn_only"),
                    owner_user_id=(row.owner_user_id or None),
                    sharing=row.sharing or SHARED,
                )
            )
        return result


@dataclass(frozen=True)
class CatalogItem:
    """One entry of ``/v1/models``. ``id`` is what the client sends as ``model``."""

    id: str
    multiplier: float
    model: Optional[str] = None  # policy model name, ``None`` for the Auto model


@dataclass(frozen=True)
class CatalogSnapshot:
    """What is offered right now, before the per-user filter."""

    cluster: tuple[CatalogItem, ...]
    # own-GPU model name -> owner User_Ids (lower case) with a usable worker that serves it.
    own: tuple[tuple[str, frozenset[str]], ...]

    def router_models(self) -> list[dict[str, Any]]:
        names = [AUTO_MODEL] + [item.id for item in self.cluster] + [OWN_GPU_PREFIX + m for m, _ in self.own]
        targets = [AUTO_MODEL] + [item.model or "" for item in self.cluster] + [OWN_GPU_PREFIX + m for m, _ in self.own]
        return [
            {
                "model_name": name,
                "litellm_params": {
                    "model": ROUTER_PROVIDER_PREFIX + target,
                    "num_retries": 0,
                    "keepalive_seconds": KEEPALIVE_SECONDS,
                },
                "model_info": {"id": f"pleiades:{name}", ROUTER_MARK: True},
            }
            for name, target in zip(names, targets)
        ]


CanUse = Callable[[str, str], bool]
RouterUpdater = Callable[[list[dict[str, Any]]], bool]


def _allow_all(user_id: str, model: str) -> bool:  # noqa: ARG001
    return True


class ModelCatalog:
    def __init__(
        self,
        catalog: CatalogService,
        directory: WorkerDirectory,
        *,
        router_updater: Optional[RouterUpdater] = None,
        can_use: CanUse = _allow_all,
    ) -> None:
        self._catalog = catalog
        self._directory = directory
        self._router_updater = router_updater
        self._can_use = can_use
        self._backends: Optional[Any] = None
        self._lock = asyncio.Lock()
        self._offered: frozenset[str] = frozenset()
        self._last_miss_sync = 0.0
        catalog.add_listener(self._on_catalog_change)

    async def _on_catalog_change(self, model: str) -> None:  # noqa: ARG002
        await self.sync()

    def attach_backends(self, source: Any) -> None:
        """Offer approved Backend_Models too. ``source.offers()`` yields one offer per model with an available
        instance (``BackendDispatcher``), so ``pleiades/<model>`` and ``/v1/models`` list them and Auto can route to them."""
        self._backends = source

    # -- computation --

    async def snapshot(self) -> CatalogSnapshot:
        entries = {e.model: e for e in await self._catalog.list_models()}
        profiles = {p.model: p for p in await self._catalog.list_profiles()}
        offers = [o for o in await self._directory.offers() if o.usable]

        cluster_models = {o.model for o in offers if o.serves_cluster}
        if self._backends is not None:
            cluster_models |= {o.model for o in await self._backends.offers()}
        items: list[CatalogItem] = []
        seen = {AUTO_MODEL}
        for name in sorted(cluster_models):
            entry = entries.get(name)
            if entry is None or entry.state is not ModelState.AVAILABLE:
                continue
            public = (entry.alias or name).strip() or name
            if public in seen or public.startswith(OWN_GPU_PREFIX):
                logger.warning("model %s skipped: the name %s is already in use", name, public)
                continue
            seen.add(public)
            profile = profiles.get(name)
            items.append(CatalogItem(public, profile.multiplier if profile else DEFAULT_MULTIPLIER, name))

        own: dict[str, set[str]] = {}
        for offer in offers:
            entry = entries.get(offer.model)
            if offer.owner_user_id and entry is not None and entry.state in OWN_GPU_STATES:
                own.setdefault(offer.model, set()).add(offer.owner_user_id.strip().lower())
        return CatalogSnapshot(
            cluster=tuple(items),
            own=tuple((model, frozenset(owners)) for model, owners in sorted(own.items())),
        )

    # -- router --

    async def sync(self) -> CatalogSnapshot:
        """Recompute the offered models and update the router when they changed."""
        async with self._lock:
            snapshot = await self.snapshot()
            wanted = snapshot.router_models()
            self._offered = frozenset(entry["model_name"] for entry in wanted)
            if self._router_updater is not None:
                # The updater is idempotent: it leaves the router alone when it already holds ``wanted``.
                try:
                    self._router_updater(wanted)
                except Exception:  # noqa: BLE001 - a router failure must not break /v1/models
                    logger.exception("router update failed")
            return snapshot

    async def ensure_offered(self, model: str) -> None:
        """Bring the router up to date when a request names a model it does not hold.

        A worker that reconnects announces its models a moment before the router learns about them, and
        the periodic sync runs only every few seconds. A request that arrives in that gap would get
        "Invalid model name" for a model that is available. The sync is limited to one per
        ``MISS_SYNC_INTERVAL`` seconds, so names that do not exist cannot load the database.
        """
        if model in self._offered:
            return
        now = time.monotonic()
        if now - self._last_miss_sync < MISS_SYNC_INTERVAL:
            return
        self._last_miss_sync = now
        try:
            await self.sync()
        except Exception:  # noqa: BLE001 - the gateway answers the request in any case
            logger.exception("catalog sync on a missing model failed")

    async def run(self, interval_seconds: float = 10.0) -> None:
        """Sync every ``interval_seconds``, so a worker going down or up reaches the router."""
        while True:
            try:
                await self.sync()
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001
                logger.exception("catalog sync failed")
            await asyncio.sleep(interval_seconds)

    # -- /v1/models --

    async def list_for(self, user_id: str) -> list[dict[str, Any]]:
        """The items of ``/v1/models`` for one user, in the order of the catalog (Auto first, shared models, then the user's own).

        The user's own models are the ones of a worker whose ``owner_user_id`` is ``user_id``.
        """
        snapshot = await self.sync()
        who = (user_id or "").strip().lower()
        created = 0
        items = [_item(AUTO_MODEL, AUTO_MULTIPLIER, created)]
        for item in snapshot.cluster:
            if item.model is not None and self._can_use(user_id, item.model):
                items.append(_item(item.id, item.multiplier, created))
        for model, owners in snapshot.own:
            if who and who in owners and self._can_use(user_id, model):
                items.append(_item(OWN_GPU_PREFIX + model, OWN_GPU_MULTIPLIER, created))
        return items

    async def list_response(self, user_id: str) -> dict[str, Any]:
        return {"object": "list", "data": await self.list_for(user_id)}


def _item(model_id: str, multiplier: float, created: int) -> dict[str, Any]:
    return {
        "id": model_id,
        "object": "model",
        "created": created,
        "owned_by": "pleiades",
        "pleiades": {"multiplier": multiplier},
    }


def merge_router_list(current: Sequence[Any], wanted: Sequence[dict[str, Any]]) -> list[Any]:
    """Router entries that Pleiades did not create, followed by ``wanted``."""

    return [entry for entry in current if not _managed(entry)] + list(wanted)


def _managed(entry: Any) -> bool:
    info = entry.get("model_info") if isinstance(entry, Mapping) else None
    return isinstance(info, Mapping) and bool(info.get(ROUTER_MARK))


def _same_entry(a: Any, b: Mapping[str, Any]) -> bool:
    return (
        isinstance(a, Mapping)
        and a.get("model_name") == b["model_name"]
        and all((a.get("litellm_params") or {}).get(k) == v for k, v in b["litellm_params"].items())
    )


def gateway_router_updater(get_router: Optional[Callable[[], Any]] = None) -> RouterUpdater:
    """Updater for the gateway router. Returns ``False`` when the router is not ready yet."""

    def default_router() -> Any:
        from litellm.proxy import proxy_server  # noqa: PLC0415

        return proxy_server.llm_router

    getter = get_router or default_router

    def update(wanted: list[dict[str, Any]]) -> bool:
        router = getter()
        if router is None:
            return False
        current = list(getattr(router, "model_list", []) or [])
        ours = [entry for entry in current if _managed(entry)]
        if len(ours) == len(wanted) and all(_same_entry(a, b) for a, b in zip(ours, wanted)):
            return True
        router.set_model_list(merge_router_list(current, wanted))
        return True

    return update


# --- ASGI route ----------------------------------------------------------------------------

Authenticate = Callable[[Any, str], Awaitable[Any]]


class ModelsRouteMiddleware:
    """Answers ``GET /v1/models`` and ``GET /models`` with the per-user list.

    The gateway list cannot hold the Auto model first, the ``minha-gpu`` entries of one owner or
    ``pleiades.multiplier``, and it does not know the worker health. Authentication is the one of
    the client listener (``authenticate(request, api_key)``). The ``user_id`` is read from the token.
    """

    PATHS = frozenset({"/v1/models", "/models"})

    def __init__(self, app: Any, catalog: ModelCatalog, authenticate: Authenticate) -> None:
        self.app = app
        self.catalog = catalog
        self.authenticate = authenticate

    async def __call__(self, scope: dict, receive: Callable, send: Callable) -> None:
        if scope["type"] != "http" or scope.get("method") != "GET" or scope.get("path") not in self.PATHS:
            await self.app(scope, receive, send)
            return
        from starlette.requests import Request  # noqa: PLC0415

        from server.auth.key_status import AuthError  # noqa: PLC0415
        from server.errors import error_response  # noqa: PLC0415

        request = Request(scope, receive)
        try:
            key = request.headers.get("authorization") or request.headers.get("x-api-key") or ""
            token = await self.authenticate(request, key)
            user_id = getattr(token, "user_id", None) or ""
            response = _json(await self.catalog.list_response(user_id))
        except AuthError as error:
            response = error_response(error.code, error.message, chat=False)
        except Exception:  # noqa: BLE001
            logger.exception("model list failed")
            response = error_response("internal_error", "Internal server error.", chat=False)
        await response(scope, receive, send)


class ModelReadyMiddleware:
    """Makes sure the router holds the requested model before the gateway looks it up.

    It reads the ``model`` field of a chat request body, calls ``ModelCatalog.ensure_offered`` and passes
    the same body on. A body above ``MAX_BUFFERED_BODY`` or one that is not JSON goes through untouched.
    """

    def __init__(self, app: Any, catalog: ModelCatalog) -> None:
        self.app = app
        self.catalog = catalog

    async def __call__(self, scope: dict, receive: Callable, send: Callable) -> None:
        if scope["type"] != "http" or scope.get("method") != "POST" or scope.get("path") not in MODEL_REQUEST_PATHS:
            await self.app(scope, receive, send)
            return
        length = dict(scope.get("headers") or []).get(b"content-length", b"0")
        try:
            too_big = int(length) > MAX_BUFFERED_BODY
        except ValueError:
            too_big = True
        if too_big:
            await self.app(scope, receive, send)
            return
        messages: list[dict] = []
        body = b""
        while True:
            message = await receive()
            messages.append(message)
            if message["type"] != "http.request":
                break
            body += message.get("body", b"")
            if not message.get("more_body", False):
                break
        model = None
        try:
            parsed = json.loads(body) if body else None
            model = parsed.get("model") if isinstance(parsed, dict) else None
        except ValueError:
            pass
        if isinstance(model, str) and model:
            await self.catalog.ensure_offered(model)
        pending = iter(messages)

        async def replay() -> dict:
            return next(pending, None) or await receive()

        await self.app(scope, replay, send)


def _json(body: dict[str, Any]) -> Any:
    from starlette.responses import JSONResponse  # noqa: PLC0415

    return JSONResponse(body, headers={"cache-control": "no-store"})
