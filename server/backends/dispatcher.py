"""Dispatcher of chat requests to External_Backend instances (requirements 15.1 to 15.9, 15.11, 16.1, 19.x).

``PleiadesProvider`` calls ``BackendDispatcher.dispatch`` for a model that a Backend_Instance offers, after the
authentication, admission and usage hooks have run. The dispatcher:

* picks an available instance of the model (circuit closed, a free slot, lowest load first);
* rejects a request above the ``max_input_tokens`` of the model before the instance is called;
* keeps at most the Backend_Concurrency_Limit in flight per instance and answers 429 with a retry hint when full;
* streams the answer as it arrives, with reasoning normalized by ``server.provider.reasoning``;
* maps a backend 429, a timeout and a connection error to ``JobFailed`` (429, 504, 502) and feeds the breaker;
* reports the instance in ``Finished`` and ``Unfinished`` so the usage row carries ``backend_instance_id``.

It yields the same ``Delta`` and ``Finished`` pieces as ``JobBroker.submit``, so the provider handles both
suppliers alike. Prompt and response text are never stored or logged here; errors carry fixed messages only.
"""

from __future__ import annotations

import asyncio
import logging
import os
import time
from collections.abc import AsyncIterator, Awaitable, Callable, Mapping
from dataclasses import dataclass, field
from typing import Any, Optional, Protocol

from server.backends.client import BackendClient, BackendError
from server.backends.health import (
    DEFAULT_FAILURES,
    DEFAULT_PROBE_SECONDS,
    DEFAULT_WINDOW_SECONDS,
    CircuitBreaker,
    probe_once,
    run_probe_loop,
)
from server.backends.limiter import InFlightLimiter
from server.backends.limits import InputTooLargeError, enforce_input_tokens
from server.backends.registry import BackendNotFound, BackendRegistry, InstanceRecord, SecretUnavailable
from server.provider.broker import Delta, Finished, JobFailed, OnUnfinished, Unfinished
from server.provider.reasoning import normalize_delta

LOGGER = logging.getLogger(__name__)

CHAT_KINDS = frozenset({"chat", "ocr"})
SPEECH_KINDS = frozenset({"speech"})
DEFAULT_RETRY_AFTER_SECONDS = 2
MODEL_MAP_TTL_SECONDS = 5.0


class ModelLocator(Protocol):
    async def instances_for(self, model: str) -> list[str]:
        """Ids of the instances that list ``model`` (``backend_models``). Empty for a Worker model."""
    async def all_models(self) -> dict[str, list[str]]:
        """Every model with the ids of the instances that list it."""


class MemoryModelLocator:
    def __init__(self, models: Optional[Mapping[str, list[str]]] = None) -> None:
        self.models: dict[str, list[str]] = {k: list(v) for k, v in (models or {}).items()}

    async def instances_for(self, model: str) -> list[str]:
        return list(self.models.get(model, []))
    async def all_models(self) -> dict[str, list[str]]:
        return {k: list(v) for k, v in self.models.items()}


class PostgresModelLocator:
    """Reads ``pleiades.backend_models``. The whole map is cached for a few seconds, so a chat request that
    goes to a Worker costs no query."""

    def __init__(
        self, database_url: str, ttl_seconds: float = MODEL_MAP_TTL_SECONDS, clock: Callable[[], float] = time.monotonic
    ) -> None:
        from sqlalchemy import create_engine  # noqa: PLC0415

        from server.database import sqlalchemy_url  # noqa: PLC0415

        self._engine = create_engine(sqlalchemy_url(database_url), pool_pre_ping=True, pool_size=1, max_overflow=0)
        self._ttl = ttl_seconds
        self._clock = clock
        self._loaded_at: Optional[float] = None
        self._map: dict[str, list[str]] = {}

    async def instances_for(self, model: str) -> list[str]:
        return list((await self.all_models()).get(model, []))
    async def all_models(self) -> dict[str, list[str]]:
        now = self._clock()
        if self._loaded_at is None or now - self._loaded_at >= self._ttl:
            self._map = await asyncio.to_thread(self._load)
            self._loaded_at = now
        return {k: list(v) for k, v in self._map.items()}

    def _load(self) -> dict[str, list[str]]:
        from sqlalchemy import text  # noqa: PLC0415

        found: dict[str, list[str]] = {}
        with self._engine.begin() as conn:
            rows = conn.execute(
                text('SELECT model, instance_id::text AS instance_id FROM "pleiades"."backend_models" ORDER BY model, instance_id')
            ).mappings()
            for row in rows:
                found.setdefault(row["model"], []).append(row["instance_id"])
        return found


@dataclass(frozen=True)
class DispatcherSettings:
    failures: int = DEFAULT_FAILURES
    window_seconds: float = DEFAULT_WINDOW_SECONDS
    probe_seconds: float = DEFAULT_PROBE_SECONDS
    retry_after: int = DEFAULT_RETRY_AFTER_SECONDS

    @classmethod
    def from_env(cls, env: Optional[Mapping[str, str]] = None) -> "DispatcherSettings":
        env = os.environ if env is None else env

        def number(name: str, default: float) -> float:
            try:
                value = float(env.get(name) or default)
            except ValueError:
                return default
            return value if value > 0 else default

        return cls(
            failures=int(number("PLEIADES_BACKEND_BREAKER_FAILURES", DEFAULT_FAILURES)),
            window_seconds=number("PLEIADES_BACKEND_BREAKER_WINDOW_SECONDS", DEFAULT_WINDOW_SECONDS),
            probe_seconds=number("PLEIADES_BACKEND_PROBE_SECONDS", DEFAULT_PROBE_SECONDS),
        )


ClientFactory = Callable[[str, Optional[str]], BackendClient]
MaxInputLookup = Callable[[str], Awaitable[Optional[int]]]


@dataclass
class _Slot:
    """What the dispatcher keeps for one instance: limiter, breaker and client."""

    limiter: InFlightLimiter
    breaker: CircuitBreaker
    client: BackendClient
    base_url: str
    record: InstanceRecord = field(repr=False)


@dataclass(frozen=True)
class BackendOffer:
    """What one model has behind the backends right now: the ``kind`` of its instances, the slots of the
    instances that are available (circuit closed) and the requests in flight on them."""
    model: str
    kinds: frozenset[str]
    capacity: int
    in_flight: int
def _failure(code: str, message: str, status: int, retry_after: Optional[int] = None) -> JobFailed:
    return JobFailed(code, message, status, retry_after)


def _backend_failure(exc: BackendError) -> JobFailed:
    """The client-facing error of a backend failure. The message never repeats what the backend sent."""
    if exc.status_code == 429:
        return _failure("rate_limited", "The backend is rate limited.", 429, exc.retry_after)
    if exc.timeout:
        return _failure("gateway_timeout", "The backend did not answer in time.", 504)
    return _failure("bad_gateway", "The backend could not complete the request.", 502)


def _counts_for_breaker(exc: BackendError) -> bool:
    """A timeout, a connection error and a 5xx count as a failure of the instance. A 4xx (429 included) does not."""
    return exc.status_code is None or exc.status_code >= 500


def _int(value: Any) -> int:
    return value if isinstance(value, int) and not isinstance(value, bool) and value > 0 else 0


class BackendDispatcher:
    def __init__(
        self,
        registry: BackendRegistry,
        locator: ModelLocator,
        *,
        settings: Optional[DispatcherSettings] = None,
        client_factory: Optional[ClientFactory] = None,
        max_input_tokens_of: Optional[MaxInputLookup] = None,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self._registry = registry
        self._locator = locator
        self._settings = settings or DispatcherSettings()
        self._client_factory = client_factory or (lambda url, key: BackendClient(url, key))
        self._max_input_tokens_of = max_input_tokens_of
        self._clock = clock
        self._slots: dict[str, _Slot] = {}

    # --- queries --------------------------------------------------------------------------------------------

    async def owns(self, model: str) -> bool:
        """True when a Backend_Instance lists ``model``: the provider sends it here instead of to a Worker."""
        return bool(await self._locator.instances_for(model))

    async def offers(self) -> list[BackendOffer]:
        """One offer per model with at least one available chat or OCR instance (the rule of ``_acquire``).
        Capacity is the sum of the concurrency limits and load the sum of the in-flight counters."""
        found: list[BackendOffer] = []
        for model, instance_ids in sorted((await self._locator.all_models()).items()):
            kinds: set[str] = set()
            capacity = in_flight = 0
            for instance_id in instance_ids:
                slot = await self._slot(instance_id)
                if slot is None or slot.record.kind not in CHAT_KINDS or not slot.breaker.available:
                    continue
                kinds.add(slot.record.kind)
                capacity += slot.limiter.limit
                in_flight += slot.limiter.in_flight
            if kinds:
                found.append(BackendOffer(model, frozenset(kinds), capacity, in_flight))
        return found
    def in_flight(self, instance_id: str) -> int:
        slot = self._slots.get(instance_id)
        return slot.limiter.in_flight if slot else 0

    def available(self, instance_id: str) -> bool:
        slot = self._slots.get(instance_id)
        return slot is None or slot.breaker.available

    async def invalidate(self, instance_id: str) -> None:
        """Drop the cached client of an instance (its URL or key changed, or it was deleted)."""
        slot = self._slots.pop(instance_id, None)
        if slot is not None:
            await slot.client.aclose()

    async def aclose(self) -> None:
        for instance_id in list(self._slots):
            await self.invalidate(instance_id)

    # --- dispatch -------------------------------------------------------------------------------------------

    async def dispatch(
        self,
        model: str,
        payload: Mapping[str, Any],
        *,
        stream: bool,
        input_estimate: int = 0,
        on_unfinished: Optional[OnUnfinished] = None,
    ) -> AsyncIterator[Delta | Finished]:
        """Run one chat request. ``payload`` is ``{"messages": [...], "params": {...}}`` as ``build_payload`` makes it.

        Raises ``JobFailed`` (from the iteration) with the status the client must receive. ``on_unfinished`` runs
        once when the request ends before ``Finished``: with no output the caller releases its reservation.
        """
        instance_id: Optional[str] = None
        slot: Optional[_Slot] = None
        chunks = text_bytes = reasoning_bytes = 0
        finished = False
        try:
            await self._check_size(model, input_estimate)
            instance_id, slot = await self._acquire(model)
            body = {**dict(payload.get("params") or {}), "messages": payload.get("messages") or [], "model": model}
            source = self._stream(slot, body) if stream else self._whole(slot, body)
            usage: Mapping[str, Any] = {}
            reason = "stop"
            async for item in source:
                if isinstance(item, Delta):
                    chunks += 1
                    text_bytes += len(item.text.encode("utf-8"))
                    reasoning_bytes += len(item.reasoning.encode("utf-8"))
                    yield item
                else:
                    reason, usage = item
            prompt = _int(usage.get("prompt_tokens")) or max(0, input_estimate)
            finished = True
            yield Finished(
                reason,
                prompt,
                _int(usage.get("completion_tokens")),
                None,
                text_bytes,
                reasoning_bytes,
                instance_id,
            )
        except BackendError as exc:
            if slot is not None and instance_id is not None and _counts_for_breaker(exc):
                await self._failed(instance_id, slot)
            raise _backend_failure(exc) from None
        finally:
            if slot is not None:
                slot.limiter.release()
            if not finished and on_unfinished is not None:
                gone = Unfinished(chunks, text_bytes + reasoning_bytes, None, instance_id)
                await asyncio.shield(self._report(on_unfinished, gone))

    @staticmethod
    async def _report(callback: OnUnfinished, gone: Unfinished) -> None:
        try:
            await callback(gone)
        except Exception:  # noqa: BLE001 - the request already failed; the reservation expires by itself
            LOGGER.exception("the usage of an unfinished backend request could not be settled")

    async def _stream(self, slot: _Slot, body: Mapping[str, Any]) -> AsyncIterator[Delta | tuple[str, Mapping[str, Any]]]:
        reason = "stop"
        usage: Mapping[str, Any] = {}
        request = {**body, "stream_options": {"include_usage": True}}
        async for chunk in slot.client.stream_chat(request):
            if isinstance(chunk.get("usage"), Mapping):
                usage = chunk["usage"]
            choices = chunk.get("choices")
            choice = choices[0] if isinstance(choices, list) and choices and isinstance(choices[0], Mapping) else None
            if choice is None:
                continue
            if isinstance(choice.get("finish_reason"), str) and choice["finish_reason"]:
                reason = choice["finish_reason"]
            delta = choice.get("delta") if isinstance(choice.get("delta"), Mapping) else None
            piece = _delta(delta)
            if piece is not None:
                yield piece
        yield reason, usage

    async def _whole(self, slot: _Slot, body: Mapping[str, Any]) -> AsyncIterator[Delta | tuple[str, Mapping[str, Any]]]:
        result = await slot.client.chat(body)
        choices = result.get("choices")
        choice = choices[0] if isinstance(choices, list) and choices and isinstance(choices[0], Mapping) else {}
        message = choice.get("message") if isinstance(choice.get("message"), Mapping) else None
        piece = _delta(message)
        if piece is not None:
            yield piece
        reason = choice.get("finish_reason") if isinstance(choice.get("finish_reason"), str) else "stop"
        usage = result.get("usage") if isinstance(result.get("usage"), Mapping) else {}
        yield reason or "stop", usage

    # --- selection ------------------------------------------------------------------------------------------

    async def _check_size(self, model: str, estimate: int) -> None:
        if self._max_input_tokens_of is None:
            return
        try:
            enforce_input_tokens(estimate, await self._max_input_tokens_of(model))
        except InputTooLargeError as exc:
            raise _failure(
                "invalid_request", f"The request is above the input limit of this model ({exc.limit} tokens).", exc.status_code
            ) from None

    async def transcribe(self, model: str, body: bytes, content_type: str) -> tuple[dict[str, Any], str]:
        """Forward a multipart transcription body to an available ``speech`` instance of ``model``.

        Returns the parsed backend answer and the id of the instance. Raises ``JobFailed`` like ``dispatch``
        (503 ``model_not_available`` when no speech instance is available). Audio and transcript are not kept.
        """
        instance_id, slot = await self._acquire(model, SPEECH_KINDS)
        try:
            return await slot.client.transcribe(body, content_type), instance_id
        except BackendError as exc:
            if _counts_for_breaker(exc):
                await self._failed(instance_id, slot)
            raise _backend_failure(exc) from None
        finally:
            slot.limiter.release()

    async def _acquire(self, model: str, kinds: frozenset[str] = CHAT_KINDS) -> tuple[str, _Slot]:
        """The least loaded available instance of ``model`` with a free slot, already acquired."""
        candidates: list[tuple[float, str, _Slot]] = []
        for instance_id in await self._locator.instances_for(model):
            slot = await self._slot(instance_id)
            if slot is not None and slot.record.kind in kinds and slot.breaker.available:
                load = slot.limiter.in_flight / max(1, slot.limiter.limit)
                candidates.append((load, instance_id, slot))
        if not candidates:
            raise _failure("model_not_available", "No backend is available for this model.", 503)
        for _, instance_id, slot in sorted(candidates, key=lambda c: (c[0], c[1])):
            if slot.limiter.try_acquire():
                return instance_id, slot
        raise _failure(
            "too_many_requests", "The backend is at its concurrency limit.", 429, self._settings.retry_after
        )

    async def _slot(self, instance_id: str) -> Optional[_Slot]:
        try:
            record = await self._registry.get_instance(instance_id)
        except BackendNotFound:
            await self.invalidate(instance_id)
            return None
        slot = self._slots.get(instance_id)
        if slot is not None and slot.base_url != record.base_url:
            await self.invalidate(instance_id)
            slot = None
        if slot is None:
            try:
                key = await self._registry.get_api_key(instance_id) if record.has_api_key else None
            except SecretUnavailable:
                LOGGER.error("the API key of backend instance %s cannot be read", instance_id)
                return None
            slot = _Slot(
                InFlightLimiter(record.concurrency_limit),
                CircuitBreaker(
                    self._settings.failures, self._settings.window_seconds, self._settings.probe_seconds, self._clock
                ),
                self._client_factory(record.base_url, key),
                record.base_url,
                record,
            )
            self._slots[instance_id] = slot
        else:
            slot.record = record
            slot.limiter.set_limit(record.concurrency_limit)
        return slot

    # --- health ---------------------------------------------------------------------------------------------

    async def _failed(self, instance_id: str, slot: _Slot) -> None:
        was_available = slot.breaker.available
        slot.breaker.record_failure()
        if was_available and not slot.breaker.available:
            LOGGER.warning("backend instance %s marked unavailable", instance_id)
            await self._store_state(instance_id, False, "circuit open after repeated failures")

    async def _store_state(self, instance_id: str, ok: bool, error: Optional[str] = None) -> None:
        try:
            await self._registry.record_probe(instance_id, ok, error)
        except BackendNotFound:
            pass
        except Exception:  # noqa: BLE001 - the in-memory breaker still holds
            LOGGER.exception("the state of backend instance %s could not be stored", instance_id)

    async def _probe(self, instance_id: str) -> bool:
        slot = self._slots.get(instance_id)
        if slot is None:
            return False
        await slot.client.get_models()
        return True

    async def _restored(self, instance_id: str, _status: str) -> None:
        LOGGER.info("backend instance %s is available again", instance_id)
        await self._store_state(instance_id, True)

    async def probe_now(self) -> list[str]:
        """Probe the open breakers that are due. Returns the instance ids restored."""
        return await probe_once({k: s.breaker for k, s in self._slots.items()}, self._probe, self._restored)

    async def run(self, stop: Optional[asyncio.Event] = None) -> None:
        """Background task: probe unavailable instances at the configured interval."""
        interval = max(1.0, min(self._settings.probe_seconds, 5.0))
        await run_probe_loop(
            lambda: {k: s.breaker for k, s in self._slots.items()}, self._probe, interval, self._restored, stop
        )


def _delta(source: Optional[Mapping[str, Any]]) -> Optional[Delta]:
    if not source:
        return None
    content, reasoning = normalize_delta(source)
    calls = source.get("tool_calls")
    tool_calls = tuple(c for c in calls if isinstance(c, dict)) if isinstance(calls, list) else ()
    if not (content or reasoning or tool_calls):
        return None
    return Delta(content, reasoning, tool_calls)


def catalog_max_input_tokens(catalog: Any) -> MaxInputLookup:
    """``max_input_tokens`` of a model as set in the Model_Catalog (``None`` when unset or the model is unknown)."""

    async def lookup(model: str) -> Optional[int]:
        entry = await catalog.get(model)
        return None if entry is None else entry.max_input_tokens

    return lookup


_active: Optional[BackendDispatcher] = None


def set_active_dispatcher(dispatcher: Optional[BackendDispatcher]) -> None:
    global _active
    _active = dispatcher


def active_dispatcher() -> Optional[BackendDispatcher]:
    return _active


__all__ = [
    "BackendDispatcher",
    "BackendOffer",
    "DispatcherSettings",
    "MemoryModelLocator",
    "ModelLocator",
    "PostgresModelLocator",
    "active_dispatcher",
    "catalog_max_input_tokens",
    "set_active_dispatcher",
]
