"""Model catalog: the model policy (states) and the model profiles.

* ``models`` holds the model policy: one state per model.
* ``model_profiles`` holds the model profile, the sheet of each model.
* ``CatalogService.announce`` is called when a worker announces a model. An unknown model is
  added with the state ``pending_approval`` and a provisional profile made from what the
  runtime reported. Known models are left untouched.
* Nothing is cached here. Every read goes to the store, so a state change applies to the next
  request without a restart. ``add_listener`` lets the router sync
  react to a change.

The module does not import the gateway, so it can be tested alone.
"""

from __future__ import annotations

import asyncio
import enum
import json
import logging
import math
from dataclasses import dataclass, field, replace
from datetime import datetime
from typing import Any, Awaitable, Callable, Mapping, Optional, Protocol

from server.audit import AuditEvent, AuditSink, log_sink
from server.governance.llamacpp_options import InvalidLlamacppSettings, validate_build, validate_options

logger = logging.getLogger(__name__)

SYSTEM_ACTOR = "system"
MIN_TIER = 1
MAX_TIER = 4
CAPABILITIES = ("vision", "tools", "reasoning", "ocr")


class ModelState(str, enum.Enum):
    """The model policy states."""

    AVAILABLE = "available"
    PENDING_APPROVAL = "pending_approval"
    UNAVAILABLE = "unavailable"
    BLOCKED = "blocked"
    LOCAL_ONLY = "local_only"


# States that need a reason, because the panel shows it to the administrator.
REASON_REQUIRED = frozenset({ModelState.UNAVAILABLE, ModelState.BLOCKED})


class CatalogError(Exception):
    """Base class of the catalog errors."""


class InvalidCatalogInput(CatalogError):
    """A value is outside what the catalog accepts."""


class VramRequired(InvalidCatalogInput):
    """A model cannot be approved because its profile has no VRAM figure (error code ``vram_required``)."""

    code = "vram_required"


class UnknownModel(CatalogError):
    """The model is not in the catalog."""


@dataclass(frozen=True)
class ModelEntry:
    model: str
    state: ModelState
    updated_by: str
    alias: Optional[str] = None
    reason: Optional[str] = None
    max_input_tokens: Optional[int] = None
    max_output_tokens: Optional[int] = None
    timeout_seconds: Optional[int] = None
    updated_at: Optional[datetime] = None


@dataclass(frozen=True)
class ModelProfile:
    model: str
    updated_by: str
    family: Optional[str] = None
    size_b: Optional[float] = None
    quantization: Optional[str] = None
    context_window: Optional[int] = None
    vram_gb: Mapping[str, Any] = field(default_factory=dict)
    capabilities: Mapping[str, bool] = field(default_factory=dict)
    tier: int = MIN_TIER
    multiplier: float = 1.0
    vllm_args: Mapping[str, Any] = field(default_factory=dict)
    llamacpp_build: Optional[str] = None  # a variant of the Worker pin file; None is the official build
    llamacpp_options: Mapping[str, Any] = field(default_factory=dict)  # allow-listed server defaults
    provisional: bool = False
    updated_at: Optional[datetime] = None


@dataclass(frozen=True)
class ModelRequest:
    """A model outside the Catalog that an Owner announced on their Personal_Worker."""

    model: str
    worker_id: str
    owner_user_id: str
    provisional_vram_gb: Optional[float] = None
    created_at: Optional[datetime] = None


GIB = 1024**3
CONTEXT_MARGIN = 1.10


def provisional_vram_gb(size_bytes: Optional[int]) -> Optional[float]:
    """Provisional VRAM figure from the runtime size: GiB plus 10% for the context, rounded up to 0.1 GB (4.3)."""
    if size_bytes is None or isinstance(size_bytes, bool) or size_bytes <= 0:
        return None
    # Tenths of a GB = size / GIB * 1.1 * 10 = size * 11 / GIB, rounded up with integer arithmetic.
    tenths = -(-(size_bytes * 11) // GIB)
    return tenths / 10


def _clean_name(model: str) -> str:
    name = (model or "").strip()
    if not name:
        raise InvalidCatalogInput("model name is empty")
    return name


def validate_profile(profile: ModelProfile) -> ModelProfile:
    """Return the profile with a clean name, or raise ``InvalidCatalogInput``."""
    if not MIN_TIER <= profile.tier <= MAX_TIER:
        raise InvalidCatalogInput(f"tier must be between {MIN_TIER} and {MAX_TIER}")
    if profile.multiplier < 0:
        raise InvalidCatalogInput("multiplier must not be negative")
    if profile.size_b is not None and profile.size_b < 0:
        raise InvalidCatalogInput("size_b must not be negative")
    if profile.context_window is not None and profile.context_window <= 0:
        raise InvalidCatalogInput("context_window must be positive")
    unknown = set(profile.capabilities) - set(CAPABILITIES)
    if unknown:
        raise InvalidCatalogInput(f"unknown capabilities: {sorted(unknown)}")
    try:
        build = validate_build(profile.llamacpp_build)
        options = validate_options(profile.llamacpp_options)
    except InvalidLlamacppSettings as exc:
        raise InvalidCatalogInput(str(exc)) from None
    return replace(profile, model=_clean_name(profile.model), llamacpp_build=build, llamacpp_options=options)


def _is_figure(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value >= 0


def has_vram_figure(profile: Optional[ModelProfile]) -> bool:
    """True when at least one runtime has a non-negative VRAM figure, directly or for the profile quantization."""
    if profile is None:
        return False
    for value in profile.vram_gb.values():
        if isinstance(value, Mapping):
            value = value.get(profile.quantization or "")
        if _is_figure(value):
            return True
    return False


def validate_vram(profile: Optional[ModelProfile]) -> None:
    """Raise ``VramRequired`` unless the profile has a VRAM figure for some runtime."""
    if not has_vram_figure(profile):
        raise VramRequired("vram_gb is required to approve a model")


# --- storage -----------------------------------------------------------------------------


class CatalogStore(Protocol):
    async def get_model(self, model: str) -> Optional[ModelEntry]: ...
    async def list_models(self) -> list[ModelEntry]: ...
    async def insert_model_if_absent(self, entry: ModelEntry) -> bool: ...
    async def update_state(
        self, model: str, state: ModelState, reason: Optional[str], updated_by: str
    ) -> Optional[ModelEntry]: ...
    async def get_profile(self, model: str) -> Optional[ModelProfile]: ...
    async def list_profiles(self) -> list[ModelProfile]: ...
    async def insert_profile_if_absent(self, profile: ModelProfile) -> bool: ...
    async def upsert_profile(self, profile: ModelProfile) -> ModelProfile: ...
    async def delete_profile(self, model: str) -> bool: ...
    async def add_request(self, request: ModelRequest) -> bool: ...
    async def list_requests(self) -> list[ModelRequest]: ...


class MemoryCatalogStore:
    """In-process store, for tests and for a gateway started without a database."""

    def __init__(self) -> None:
        self._models: dict[str, ModelEntry] = {}
        self._profiles: dict[str, ModelProfile] = {}
        self._requests: dict[tuple[str, str], ModelRequest] = {}

    async def add_request(self, request: ModelRequest) -> bool:
        key = (request.model, request.worker_id)
        if key in self._requests:
            return False
        self._requests[key] = replace(request, created_at=self._now())
        return True

    async def list_requests(self) -> list[ModelRequest]:
        return [self._requests[key] for key in sorted(self._requests)]

    @staticmethod
    def _now() -> datetime:
        return datetime.now().astimezone()

    async def get_model(self, model: str) -> Optional[ModelEntry]:
        return self._models.get(model)

    async def list_models(self) -> list[ModelEntry]:
        return [self._models[name] for name in sorted(self._models)]

    async def insert_model_if_absent(self, entry: ModelEntry) -> bool:
        if entry.model in self._models:
            return False
        self._models[entry.model] = replace(entry, updated_at=self._now())
        return True

    async def update_state(
        self, model: str, state: ModelState, reason: Optional[str], updated_by: str
    ) -> Optional[ModelEntry]:
        current = self._models.get(model)
        if current is None:
            return None
        updated = replace(current, state=state, reason=reason, updated_by=updated_by, updated_at=self._now())
        self._models[model] = updated
        return updated

    async def get_profile(self, model: str) -> Optional[ModelProfile]:
        return self._profiles.get(model)

    async def list_profiles(self) -> list[ModelProfile]:
        return [self._profiles[name] for name in sorted(self._profiles)]

    async def insert_profile_if_absent(self, profile: ModelProfile) -> bool:
        if profile.model in self._profiles:
            return False
        self._profiles[profile.model] = replace(profile, updated_at=self._now())
        return True

    async def upsert_profile(self, profile: ModelProfile) -> ModelProfile:
        stored = replace(profile, updated_at=self._now())
        self._profiles[profile.model] = stored
        return stored

    async def delete_profile(self, model: str) -> bool:
        return self._profiles.pop(model, None) is not None


_MODEL_COLUMNS = "model, alias, state, reason, max_input_tokens, max_output_tokens, timeout_seconds, updated_by, updated_at"
_PROFILE_COLUMNS = (
    "model, family, size_b, quantization, context_window, vram_gb, capabilities, tier, multiplier, "
    "vllm_args, llamacpp_build, llamacpp_options, provisional, updated_by, updated_at"
)


class PostgresCatalogStore:
    """``pleiades.models`` and ``pleiades.model_profiles`` through SQLAlchemy and psycopg, run in a worker thread."""

    def __init__(self, database_url: str) -> None:
        from sqlalchemy import create_engine  # noqa: PLC0415

        from server.database import sqlalchemy_url  # noqa: PLC0415

        self._engine = create_engine(sqlalchemy_url(database_url), pool_pre_ping=True, pool_size=2, max_overflow=0)

    # -- row mapping --

    @staticmethod
    def _model(row: Any) -> ModelEntry:
        return ModelEntry(
            model=row.model,
            alias=row.alias,
            state=ModelState(row.state),
            reason=row.reason,
            max_input_tokens=row.max_input_tokens,
            max_output_tokens=row.max_output_tokens,
            timeout_seconds=row.timeout_seconds,
            updated_by=row.updated_by,
            updated_at=row.updated_at,
        )

    @staticmethod
    def _profile(row: Any) -> ModelProfile:
        return ModelProfile(
            model=row.model,
            family=row.family,
            size_b=float(row.size_b) if row.size_b is not None else None,
            quantization=row.quantization,
            context_window=row.context_window,
            vram_gb=row.vram_gb or {},
            capabilities=row.capabilities or {},
            tier=int(row.tier),
            multiplier=float(row.multiplier),
            vllm_args=row.vllm_args or {},
            llamacpp_build=row.llamacpp_build,
            llamacpp_options=row.llamacpp_options or {},
            provisional=bool(row.provisional),
            updated_by=row.updated_by,
            updated_at=row.updated_at,
        )

    @staticmethod
    def _profile_params(profile: ModelProfile) -> dict[str, Any]:
        return {
            "model": profile.model,
            "family": profile.family,
            "size_b": profile.size_b,
            "quantization": profile.quantization,
            "context_window": profile.context_window,
            "vram_gb": json.dumps(dict(profile.vram_gb)),
            "capabilities": json.dumps(dict(profile.capabilities)),
            "tier": profile.tier,
            "multiplier": profile.multiplier,
            "vllm_args": json.dumps(dict(profile.vllm_args)),
            "llamacpp_build": profile.llamacpp_build,
            "llamacpp_options": json.dumps(dict(profile.llamacpp_options)),
            "provisional": profile.provisional,
            "by": profile.updated_by,
        }

    _PROFILE_VALUES = (
        ":model, :family, :size_b, :quantization, :context_window, CAST(:vram_gb AS jsonb), "
        "CAST(:capabilities AS jsonb), :tier, :multiplier, CAST(:vllm_args AS jsonb), :llamacpp_build, CAST(:llamacpp_options AS jsonb), :provisional, :by, now()"
    )

    # -- models --

    async def get_model(self, model: str) -> Optional[ModelEntry]:
        return await asyncio.to_thread(self._get_model, model)

    def _get_model(self, model: str) -> Optional[ModelEntry]:
        from sqlalchemy import text  # noqa: PLC0415

        with self._engine.connect() as conn:
            row = conn.execute(
                text(f'SELECT {_MODEL_COLUMNS} FROM "pleiades"."models" WHERE model = :model'), {"model": model}
            ).first()
        return self._model(row) if row is not None else None

    async def list_models(self) -> list[ModelEntry]:
        return await asyncio.to_thread(self._list_models)

    def _list_models(self) -> list[ModelEntry]:
        from sqlalchemy import text  # noqa: PLC0415

        with self._engine.connect() as conn:
            rows = conn.execute(text(f'SELECT {_MODEL_COLUMNS} FROM "pleiades"."models" ORDER BY model'))
            return [self._model(row) for row in rows]

    async def insert_model_if_absent(self, entry: ModelEntry) -> bool:
        return await asyncio.to_thread(self._insert_model, entry)

    def _insert_model(self, entry: ModelEntry) -> bool:
        from sqlalchemy import text  # noqa: PLC0415

        with self._engine.begin() as conn:
            row = conn.execute(
                text(
                    'INSERT INTO "pleiades"."models" (model, alias, state, reason, max_input_tokens, '
                    "max_output_tokens, timeout_seconds, updated_by) VALUES (:model, :alias, :state, :reason, "
                    ":max_in, :max_out, :timeout, :by) ON CONFLICT (model) DO NOTHING RETURNING model"
                ),
                {
                    "model": entry.model,
                    "alias": entry.alias,
                    "state": entry.state.value,
                    "reason": entry.reason,
                    "max_in": entry.max_input_tokens,
                    "max_out": entry.max_output_tokens,
                    "timeout": entry.timeout_seconds,
                    "by": entry.updated_by,
                },
            ).first()
        return row is not None

    async def update_state(
        self, model: str, state: ModelState, reason: Optional[str], updated_by: str
    ) -> Optional[ModelEntry]:
        return await asyncio.to_thread(self._update_state, model, state, reason, updated_by)

    def _update_state(
        self, model: str, state: ModelState, reason: Optional[str], updated_by: str
    ) -> Optional[ModelEntry]:
        from sqlalchemy import text  # noqa: PLC0415

        with self._engine.begin() as conn:
            row = conn.execute(
                text(
                    'UPDATE "pleiades"."models" SET state = :state, reason = :reason, updated_by = :by, '
                    f"updated_at = now() WHERE model = :model RETURNING {_MODEL_COLUMNS}"
                ),
                {"model": model, "state": state.value, "reason": reason, "by": updated_by},
            ).first()
        return self._model(row) if row is not None else None

    # -- profiles --

    async def get_profile(self, model: str) -> Optional[ModelProfile]:
        return await asyncio.to_thread(self._get_profile, model)

    def _get_profile(self, model: str) -> Optional[ModelProfile]:
        from sqlalchemy import text  # noqa: PLC0415

        with self._engine.connect() as conn:
            row = conn.execute(
                text(f'SELECT {_PROFILE_COLUMNS} FROM "pleiades"."model_profiles" WHERE model = :model'),
                {"model": model},
            ).first()
        return self._profile(row) if row is not None else None

    async def list_profiles(self) -> list[ModelProfile]:
        return await asyncio.to_thread(self._list_profiles)

    def _list_profiles(self) -> list[ModelProfile]:
        from sqlalchemy import text  # noqa: PLC0415

        with self._engine.connect() as conn:
            rows = conn.execute(text(f'SELECT {_PROFILE_COLUMNS} FROM "pleiades"."model_profiles" ORDER BY model'))
            return [self._profile(row) for row in rows]

    async def insert_profile_if_absent(self, profile: ModelProfile) -> bool:
        return await asyncio.to_thread(self._insert_profile, profile)

    def _insert_profile(self, profile: ModelProfile) -> bool:
        from sqlalchemy import text  # noqa: PLC0415

        with self._engine.begin() as conn:
            row = conn.execute(
                text(
                    f'INSERT INTO "pleiades"."model_profiles" ({_PROFILE_COLUMNS}) VALUES ({self._PROFILE_VALUES}) '
                    "ON CONFLICT (model) DO NOTHING RETURNING model"
                ),
                self._profile_params(profile),
            ).first()
        return row is not None

    async def upsert_profile(self, profile: ModelProfile) -> ModelProfile:
        return await asyncio.to_thread(self._upsert_profile, profile)

    def _upsert_profile(self, profile: ModelProfile) -> ModelProfile:
        from sqlalchemy import text  # noqa: PLC0415

        with self._engine.begin() as conn:
            row = conn.execute(
                text(
                    f'INSERT INTO "pleiades"."model_profiles" ({_PROFILE_COLUMNS}) VALUES ({self._PROFILE_VALUES}) '
                    "ON CONFLICT (model) DO UPDATE SET family = EXCLUDED.family, size_b = EXCLUDED.size_b, "
                    "quantization = EXCLUDED.quantization, context_window = EXCLUDED.context_window, "
                    "vram_gb = EXCLUDED.vram_gb, capabilities = EXCLUDED.capabilities, tier = EXCLUDED.tier, "
                    "multiplier = EXCLUDED.multiplier, vllm_args = EXCLUDED.vllm_args, llamacpp_build = EXCLUDED.llamacpp_build, "
                    "llamacpp_options = EXCLUDED.llamacpp_options, "
                    "provisional = EXCLUDED.provisional, updated_by = EXCLUDED.updated_by, updated_at = now() "
                    f"RETURNING {_PROFILE_COLUMNS}"
                ),
                self._profile_params(profile),
            ).first()
        return self._profile(row)

    async def add_request(self, request: ModelRequest) -> bool:
        return await asyncio.to_thread(self._add_request, request)

    def _add_request(self, request: ModelRequest) -> bool:
        from sqlalchemy import text  # noqa: PLC0415

        with self._engine.begin() as conn:
            row = conn.execute(
                text(
                    'INSERT INTO "pleiades"."model_requests" (model, worker_id, user_id, provisional_vram_gb) '
                    "VALUES (:model, :worker, CAST(:uid AS uuid), :vram) ON CONFLICT (model, worker_id) DO NOTHING "
                    "RETURNING model"
                ),
                {
                    "model": request.model,
                    "worker": request.worker_id,
                    "uid": request.owner_user_id,
                    "vram": request.provisional_vram_gb,
                },
            ).first()
        return row is not None

    async def list_requests(self) -> list[ModelRequest]:
        return await asyncio.to_thread(self._list_requests)

    def _list_requests(self) -> list[ModelRequest]:
        from sqlalchemy import text  # noqa: PLC0415

        with self._engine.connect() as conn:
            rows = conn.execute(
                text(
                    "SELECT model, worker_id, user_id::text AS user_id, provisional_vram_gb, created_at "
                    'FROM "pleiades"."model_requests" ORDER BY created_at, model, worker_id'
                )
            )
            return [
                ModelRequest(
                    r.model,
                    r.worker_id,
                    r.user_id,
                    float(r.provisional_vram_gb) if r.provisional_vram_gb is not None else None,
                    r.created_at,
                )
                for r in rows
            ]

    async def delete_profile(self, model: str) -> bool:
        return await asyncio.to_thread(self._delete_profile, model)

    def _delete_profile(self, model: str) -> bool:
        from sqlalchemy import text  # noqa: PLC0415

        with self._engine.begin() as conn:
            row = conn.execute(
                text('DELETE FROM "pleiades"."model_profiles" WHERE model = :model RETURNING model'),
                {"model": model},
            ).first()
        return row is not None


# --- service -----------------------------------------------------------------------------

ChangeListener = Callable[[str], Awaitable[None]]


class CatalogService:
    """model policy and model profile operations. State changes are audited."""

    def __init__(self, store: CatalogStore, audit: AuditSink = log_sink) -> None:
        self._store = store
        self._audit = audit
        self._listeners: list[ChangeListener] = []

    def add_listener(self, listener: ChangeListener) -> None:
        """Call ``listener(model)`` after every change of a state or a profile."""
        self._listeners.append(listener)

    async def _notify(self, model: str) -> None:
        for listener in self._listeners:
            try:
                await listener(model)
            except Exception:  # noqa: BLE001 - a failing listener must not undo the change
                logger.exception("catalog listener failed for model %s", model)

    # -- policy --

    async def announce(
        self,
        model: str,
        runtime: str,
        *,
        family: Optional[str] = None,
        size_b: Optional[float] = None,
        quantization: Optional[str] = None,
        context_window: Optional[int] = None,
        capabilities: Optional[Mapping[str, bool]] = None,
        vram_gb: Optional[float] = None,
        size_bytes: Optional[int] = None,
        worker_id: Optional[str] = None,
        owner_user_id: Optional[str] = None,
        max_input_tokens: Optional[int] = None,
        multiplier: Optional[float] = None,
    ) -> ModelEntry:
        """Register a model announced by a worker. A known model is returned unchanged.

        An unknown model gets the state ``pending_approval`` and a provisional profile with
        the data the runtime reported. ``vram_gb`` is stored under the runtime name.

        When the worker is a Personal_Worker (``worker_id`` and ``owner_user_id``) and the model is
        ``pending_approval``, the announcement is stored as a Model_Request (4.1). A request that
        brings ``size_bytes`` but no ``vram_gb`` gets a provisional ``vram_gb`` from the size (4.3).

        A backend model passes ``max_input_tokens`` and ``multiplier``. They are stored as the defaults that
        apply when an administrator approves the model (15.10, 19.4), and the administrator can edit them.
        """
        name = _clean_name(model)
        requested = bool(owner_user_id and worker_id)
        provisional = provisional_vram_gb(size_bytes) if requested and vram_gb is None else None
        figure = vram_gb if vram_gb is not None else provisional
        existing = await self._store.get_model(name)
        if existing is not None:
            if requested and existing.state is ModelState.PENDING_APPROVAL:
                await self._store.add_request(ModelRequest(name, str(worker_id), str(owner_user_id), figure))
            return existing
        if max_input_tokens is not None and (isinstance(max_input_tokens, bool) or max_input_tokens <= 0):
            raise InvalidCatalogInput("max_input_tokens must be positive")
        entry = ModelEntry(
            model=name, state=ModelState.PENDING_APPROVAL, updated_by=SYSTEM_ACTOR, max_input_tokens=max_input_tokens
        )
        created = await self._store.insert_model_if_absent(entry)
        if created:
            profile = validate_profile(
                ModelProfile(
                    model=name,
                    family=family,
                    size_b=size_b,
                    quantization=quantization,
                    context_window=context_window,
                    vram_gb={runtime: figure} if figure is not None else {},
                    capabilities={k: bool(v) for k, v in (capabilities or {}).items() if k in CAPABILITIES},
                    multiplier=1.0 if multiplier is None else multiplier,
                    provisional=True,
                    updated_by=SYSTEM_ACTOR,
                )
            )
            await self._store.insert_profile_if_absent(profile)
            if requested:
                await self._store.add_request(ModelRequest(name, str(worker_id), str(owner_user_id), figure))
            await self._audit(
                AuditEvent(SYSTEM_ACTOR, "model.announced", name, "", details={"state": entry.state.value})
            )
            await self._notify(name)
        stored = await self._store.get_model(name)
        return stored if stored is not None else entry

    async def list_requests(self) -> list[ModelRequest]:
        """Model_Requests whose model is still ``pending_approval`` (4.6)."""
        states = {e.model: e.state for e in await self._store.list_models()}
        return [r for r in await self._store.list_requests() if states.get(r.model) is ModelState.PENDING_APPROVAL]

    async def get(self, model: str) -> Optional[ModelEntry]:
        return await self._store.get_model(model)

    async def list_models(self) -> list[ModelEntry]:
        return await self._store.list_models()

    async def state_of(self, model: str) -> Optional[ModelState]:
        entry = await self._store.get_model(model)
        return entry.state if entry is not None else None

    async def is_available(self, model: str) -> bool:
        return await self.state_of(model) is ModelState.AVAILABLE

    async def available_models(self) -> list[ModelEntry]:
        return [e for e in await self._store.list_models() if e.state is ModelState.AVAILABLE]

    async def set_state(
        self,
        model: str,
        state: ModelState,
        *,
        actor: str,
        reason: Optional[str] = None,
        origin_ip: str = "",
    ) -> ModelEntry:
        """Change the state of a model. Raises ``UnknownModel`` or ``InvalidCatalogInput``.

        Approving (``AVAILABLE``) a model whose profile has no VRAM figure raises ``VramRequired``.
        """
        state = ModelState(state)
        clean_reason = (reason or "").strip() or None
        if state in REASON_REQUIRED and clean_reason is None:
            raise InvalidCatalogInput(f"a reason is required for the state {state.value}")
        if state not in REASON_REQUIRED:
            clean_reason = None
        name = _clean_name(model)
        previous = await self._store.get_model(name)
        if previous is None:
            raise UnknownModel(name)
        if state is ModelState.AVAILABLE:
            validate_vram(await self._store.get_profile(name))
        updated = await self._store.update_state(name, state, clean_reason, actor)
        if updated is None:
            raise UnknownModel(name)
        await self._audit(
            AuditEvent(
                actor,
                "model.state_changed",
                name,
                origin_ip,
                details={"from": previous.state.value, "to": state.value},
            )
        )
        await self._notify(name)
        return updated

    # -- profiles --

    async def get_profile(self, model: str) -> Optional[ModelProfile]:
        return await self._store.get_profile(model)

    async def multiplier_of(self, model: str) -> float:
        """Multiplier of a model for the next request. A model without a profile weighs 1."""
        profile = await self._store.get_profile(model)
        return profile.multiplier if profile is not None else 1.0

    async def list_profiles(self) -> list[ModelProfile]:
        return await self._store.list_profiles()

    async def save_profile(self, profile: ModelProfile, *, actor: str, origin_ip: str = "") -> ModelProfile:
        """Create or edit a profile. A profile saved by an administrator is no longer provisional."""
        checked = validate_profile(replace(profile, provisional=False, updated_by=actor))
        previous = await self._store.get_profile(checked.model)
        stored = await self._store.upsert_profile(checked)
        await self._audit(AuditEvent(actor, "model_profile.saved", stored.model, origin_ip))
        if previous is not None and previous.multiplier != stored.multiplier:
            await self._audit(
                AuditEvent(
                    actor,
                    "model_profile.multiplier_changed",
                    stored.model,
                    origin_ip,
                    details={"from": previous.multiplier, "to": stored.multiplier},
                )
            )
        await self._notify(stored.model)
        return stored

    async def delete_profile(self, model: str, *, actor: str, origin_ip: str = "") -> bool:
        name = _clean_name(model)
        removed = await self._store.delete_profile(name)
        if removed:
            await self._audit(AuditEvent(actor, "model_profile.deleted", name, origin_ip))
            await self._notify(name)
        return removed
