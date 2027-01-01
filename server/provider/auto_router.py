"""Choice, session affinity and decision log of the Auto model.

``choose`` is a pure function: among the available models that have the capabilities the request needs, it takes
the lowest tier at or above the classified tier that has free capacity. With no free capacity at that level it
takes the next level with capacity, and when every adequate model is busy it takes the lowest adequate tier with the
smallest queue. When no model reaches the tier it takes the nearest tier below and marks the choice ``downgraded``.

``AutoRouter.resolve`` classifies a request, reuses the model pinned to ``(e-mail, x-pleiades-session-id)`` for
30 minutes when it still fits, records the decision (tier, model, downgraded, never content) and returns the choice.
The module does not import the gateway, so it can be tested alone.
"""

from __future__ import annotations

import asyncio
import logging
import time
from dataclasses import dataclass
from typing import Any, Awaitable, Callable, Mapping, Optional, Protocol, Sequence

from server.governance.catalog import CatalogService, ModelState
from server.governance.model_catalog import ModelCatalog
from server.provider.auto import AutoSettings, Needs, classify
from server.workers.pause import serving_sql

logger = logging.getLogger(__name__)

AFFINITY_SECONDS = 30 * 60
MAX_AFFINITY_ENTRIES = 10_000
SESSION_HEADER = "x-pleiades-session-id"
ROUTED_HEADER = "x-pleiades-routed-model"
AUTO_MODEL = "auto"
OCR = "ocr"
REQUESTED_MODEL_KEY = "pleiades_requested_model"
ROUTED_KEY = "pleiades_routed_model"


@dataclass(frozen=True)
class Candidate:
    model: str
    public: str
    tier: int
    capabilities: frozenset[str] = frozenset()
    capacity: int = 1
    load: int = 0

    @property
    def free(self) -> bool:
        return self.load < self.capacity

    @property
    def pressure(self) -> float:
        return self.load / max(self.capacity, 1)


@dataclass(frozen=True)
class Choice:
    candidate: Candidate
    downgraded: bool


def choose(tier: int, needs: Needs, candidates: Sequence[Candidate]) -> Optional[Choice]:
    required = frozenset(needs.capabilities())
    # An OCR model is never a general chat choice: Auto takes it only when the request asks for OCR (19.3).
    fit = [c for c in candidates if required <= c.capabilities and (OCR in required or OCR not in c.capabilities)]
    adequate = [c for c in fit if c.tier >= tier]
    if adequate:
        return Choice(min(adequate, key=lambda c: (not c.free, c.tier, c.pressure, c.model)), False)
    below = [c for c in fit if c.tier < tier]
    if not below:
        return None
    nearest = max(c.tier for c in below)
    closest = [c for c in below if c.tier == nearest]
    return Choice(min(closest, key=lambda c: (not c.free, c.pressure, c.model)), True)


class AffinityCache:
    """Model pinned to one conversation. Every use renews the entry."""

    def __init__(
        self,
        ttl_seconds: float = AFFINITY_SECONDS,
        clock: Callable[[], float] = time.monotonic,
        max_entries: int = MAX_AFFINITY_ENTRIES,
    ) -> None:
        self._ttl = ttl_seconds
        self._clock = clock
        self._max = max_entries
        self._entries: dict[tuple[str, str], tuple[str, float]] = {}

    def get(self, user_id: str, session_id: str) -> Optional[str]:
        key = (user_id.strip().lower(), session_id)
        entry = self._entries.get(key)
        if entry is None:
            return None
        if entry[1] <= self._clock():
            del self._entries[key]
            return None
        return entry[0]

    def put(self, user_id: str, session_id: str, model: str) -> None:
        now = self._clock()
        if len(self._entries) >= self._max:
            self._entries = {k: v for k, v in self._entries.items() if v[1] > now}
        while len(self._entries) >= self._max:
            del self._entries[next(iter(self._entries))]
        self._entries[(user_id.strip().lower(), session_id)] = (model, now + self._ttl)


@dataclass(frozen=True)
class Decision:
    user_id: str
    tier: int
    model: str
    downgraded: bool


class DecisionStore(Protocol):
    async def add(self, decision: Decision) -> None: ...


class MemoryDecisionStore:
    def __init__(self) -> None:
        self.decisions: list[Decision] = []

    async def add(self, decision: Decision) -> None:
        self.decisions.append(decision)


class PostgresDecisionStore:
    def __init__(self, database_url: str) -> None:
        from sqlalchemy import create_engine  # noqa: PLC0415

        from server.database import sqlalchemy_url  # noqa: PLC0415

        self._engine = create_engine(sqlalchemy_url(database_url), pool_pre_ping=True, pool_size=1, max_overflow=0)

    async def add(self, decision: Decision) -> None:
        await asyncio.to_thread(self._add, decision)

    def _add(self, decision: Decision) -> None:
        from sqlalchemy import text  # noqa: PLC0415

        with self._engine.begin() as conn:
            conn.execute(
                text(
                    'INSERT INTO "pleiades"."auto_decisions" (user_id, tier, model, downgraded) '
                    "VALUES (CAST(:user_id AS uuid), :tier, :model, :downgraded)"
                ),
                {
                    "user_id": decision.user_id.strip().lower(),
                    "tier": decision.tier,
                    "model": decision.model,
                    "downgraded": decision.downgraded,
                },
            )


LoadProbe = Callable[[], Awaitable[Mapping[str, tuple[int, int]]]]


class PostgresLoadProbe:
    """Per model: ``(queued + running jobs, slots of the online workers)``."""

    def __init__(self, database_url: str) -> None:
        from sqlalchemy import create_engine  # noqa: PLC0415

        from server.database import sqlalchemy_url  # noqa: PLC0415

        self._engine = create_engine(sqlalchemy_url(database_url), pool_pre_ping=True, pool_size=1, max_overflow=0)

    async def __call__(self) -> Mapping[str, tuple[int, int]]:
        return await asyncio.to_thread(self._read)

    def _read(self) -> Mapping[str, tuple[int, int]]:
        from sqlalchemy import text  # noqa: PLC0415

        with self._engine.connect() as conn:
            loads = {
                row.model: int(row.n)
                for row in conn.execute(
                    text(
                        'SELECT model, count(*) AS n FROM "pleiades"."jobs" '
                        "WHERE state IN ('queued', 'leased', 'running') GROUP BY model"
                    )
                )
            }
            capacities = {
                row.model: int(row.slots)
                for row in conn.execute(
                    text(
                        "SELECT m.model, sum(greatest(1, m.max_concurrency)) AS slots "
                        'FROM "pleiades"."worker_models" m JOIN "pleiades"."workers" w ON w.id::text = m.worker_id '
                        f"WHERE {serving_sql('w')} GROUP BY m.model"
                    )
                )
            }
        return {model: (loads.get(model, 0), slots) for model, slots in capacities.items()}


class BackendSource(Protocol):
    """``BackendDispatcher`` satisfies it: one offer per model with an available chat or OCR instance."""
    async def offers(self) -> Sequence[Any]: ...
@dataclass(frozen=True)
class Resolution:
    model: str
    public: str
    tier: int
    downgraded: bool


class AutoRouter:
    def __init__(
        self,
        models: ModelCatalog,
        catalog: CatalogService,
        load: LoadProbe,
        decisions: DecisionStore,
        settings: AutoSettings = AutoSettings(),
        affinity: Optional[AffinityCache] = None,
        backends: Optional[BackendSource] = None,
    ) -> None:
        self._backends = backends
        self._models = models
        self._catalog = catalog
        self._load = load
        self._decisions = decisions
        self._settings = settings
        self._affinity = affinity or AffinityCache()

    async def candidates(self) -> list[Candidate]:
        snapshot = await self._models.snapshot()
        profiles = {p.model: p for p in await self._catalog.list_profiles()}
        loads = await self._load()
        found: list[Candidate] = []
        # The catalog lists backend models too; they get their capacity and load from the backend offer below.
        backend_models = {o.model for o in await self._backends.offers()} if self._backends is not None else set()
        for item in snapshot.cluster:
            if item.model is None or item.model in backend_models:
                continue
            profile = profiles.get(item.model)
            load, capacity = loads.get(item.model, (0, 1))
            found.append(
                Candidate(
                    model=item.model,
                    public=item.id,
                    tier=profile.tier if profile else 1,
                    capabilities=frozenset(name for name, on in (profile.capabilities if profile else {}).items() if on),
                    capacity=capacity,
                    load=load,
                )
            )
        found.extend(await self._backend_candidates(profiles, {c.model for c in found}, {c.public for c in found}))
        return found
    async def _backend_candidates(
        self, profiles: Mapping[str, Any], taken_models: set[str], taken_names: set[str]
    ) -> list[Candidate]:
        """Approved Backend_Models with an available instance (17.1, 17.6). Tier and capabilities come from the
        profile (17.2). Capacity is the sum of the concurrency limits and load the in-flight count (17.3)."""
        if self._backends is None:
            return []
        entries = {e.model: e for e in await self._catalog.list_models()}
        found: list[Candidate] = []
        for offer in await self._backends.offers():
            entry = entries.get(offer.model)
            if entry is None or entry.state is not ModelState.AVAILABLE or offer.model in taken_models:
                continue
            public = (entry.alias or offer.model).strip() or offer.model
            if public in taken_names or public == AUTO_MODEL:
                continue
            taken_names.add(public)
            profile = profiles.get(offer.model)
            capabilities = {name for name, on in (profile.capabilities if profile else {}).items() if on}
            if OCR in offer.kinds:
                capabilities.add(OCR)
            found.append(
                Candidate(
                    model=offer.model,
                    public=public,
                    tier=profile.tier if profile else 1,
                    capabilities=frozenset(capabilities),
                    capacity=max(offer.capacity, 1),
                    load=offer.in_flight,
                )
            )
        return found

    async def resolve(
        self,
        user_id: str,
        session_id: Optional[str],
        messages: Sequence[Any],
        params: Optional[Mapping[str, Any]] = None,
    ) -> Optional[Resolution]:
        classification = await classify(messages, params, self._settings)
        candidates = await self.candidates()
        choice = self._pinned(user_id, session_id, classification.tier, classification.needs, candidates)
        choice = choice or choose(classification.tier, classification.needs, candidates)
        if choice is None:
            return None
        if session_id:
            self._affinity.put(user_id, session_id, choice.candidate.model)
        picked = choice.candidate
        try:
            await self._decisions.add(Decision(user_id, classification.tier, picked.model, choice.downgraded))
        except Exception:  # noqa: BLE001 - the choice is made, the log is only for the panel
            logger.exception("auto decision could not be recorded")
        return Resolution(picked.model, picked.public, classification.tier, choice.downgraded)

    def _pinned(
        self, user_id: str, session_id: Optional[str], tier: int, needs: Needs, candidates: Sequence[Candidate]
    ) -> Optional[Choice]:
        pinned = self._affinity.get(user_id, session_id) if session_id else None
        if pinned is None:
            return None
        required = frozenset(needs.capabilities())
        found = next(
            (
                c
                for c in candidates
                if c.model == pinned and required <= c.capabilities and (OCR in required or OCR not in c.capabilities)
            ),
            None,
        )
        return Choice(found, found.tier < tier) if found else None


class AutoUnavailable(Exception):
    def __init__(self, message: str, status: int, code: str) -> None:
        super().__init__(message)
        self.message = message
        self.status = status
        self.code = code


def session_of(data: Mapping[str, Any]) -> Optional[str]:
    metadata = data.get("metadata")
    sources = (
        (data.get("proxy_server_request") or {}).get("headers"),
        metadata.get("headers") if isinstance(metadata, Mapping) else None,
    )
    for headers in sources:
        if not isinstance(headers, Mapping):
            continue
        for name, value in headers.items():
            if isinstance(name, str) and name.lower() == SESSION_HEADER and isinstance(value, str) and value.strip():
                return value.strip()
    return None


async def rewrite_request(router: AutoRouter, user_id: str, data: dict[str, Any]) -> dict[str, Any]:
    """Replace ``auto`` in a chat request by the model chosen for it. Raises ``AutoUnavailable``."""
    try:
        resolution = await router.resolve(user_id, session_of(data), data.get("messages") or [], data)
    except Exception:  # noqa: BLE001
        logger.exception("auto model could not be resolved")
        raise AutoUnavailable("The Auto model could not choose a model.", 503, "service_unavailable") from None
    if resolution is None:
        raise AutoUnavailable("No model is available for the Auto model.", 404, "model_not_available")
    metadata = data.get("metadata")
    if not isinstance(metadata, dict):
        metadata = {}
        data["metadata"] = metadata
    metadata[REQUESTED_MODEL_KEY] = AUTO_MODEL
    metadata[ROUTED_KEY] = resolution.public
    data["model"] = resolution.public
    return data


def routed_headers(data: Mapping[str, Any]) -> Optional[dict[str, str]]:
    metadata = data.get("metadata")
    routed = metadata.get(ROUTED_KEY) if isinstance(metadata, Mapping) else None
    return {ROUTED_HEADER: routed} if isinstance(routed, str) and routed else None


_active: Optional[AutoRouter] = None


def set_active_auto(router: Optional[AutoRouter]) -> None:
    global _active
    _active = router


def active_auto() -> Optional[AutoRouter]:
    return _active
