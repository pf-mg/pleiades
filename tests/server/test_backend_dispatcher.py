"""BackendDispatcher against the fake backend: streaming, error mapping, limits, breaker and usage row."""
from __future__ import annotations

import asyncio
import json
import uuid
from typing import Any

import httpx
import pytest

from server.backends.client import BackendClient
from server.backends.dispatcher import (
    BackendDispatcher,
    DispatcherSettings,
    MemoryModelLocator,
    set_active_dispatcher,
)
from server.backends.registry import BackendRegistry, MemoryBackendStore
from server.provider.broker import Delta, Finished, JobFailed, Unfinished
from tests.server.fixtures.fake_backend import FakeBackend

PAYLOAD = {"messages": [{"role": "user", "content": "SECRET-PROMPT-TEXT"}], "params": {"temperature": 0.1}}


async def build(
    fb: FakeBackend,
    *,
    limit: int = 2,
    kind: str = "chat",
    model: str = "fake-chat",
    timeout: float | None = None,
    failures: int = 3,
    max_input: int | None = None,
    api_key: str | None = None,
) -> tuple[BackendDispatcher, BackendRegistry, str]:
    registry = BackendRegistry(MemoryBackendStore(), seal=lambda k: k.encode(), open_=lambda b: b.decode())
    backend = await registry.create_backend("supplier", "tester")
    instance = await registry.add_instance(backend.id, kind, fb.base_url, limit, api_key)
    factory = None
    if timeout is not None:
        factory = lambda url, key: BackendClient(url, key, timeout=httpx.Timeout(timeout))  # noqa: E731

    async def max_input_of(_model: str) -> int | None:
        return max_input

    dispatcher = BackendDispatcher(
        registry,
        MemoryModelLocator({model: [instance.id]}),
        settings=DispatcherSettings(failures=failures, window_seconds=60, probe_seconds=0.01),
        client_factory=factory,
        max_input_tokens_of=max_input_of,
    )
    return dispatcher, registry, instance.id


async def collect(pieces: Any) -> list[Any]:
    return [piece async for piece in pieces]


def test_stream_normalizes_reasoning_and_reports_instance() -> None:
    async def scenario() -> None:
        with FakeBackend() as fb:
            fb.reasoning = True
            dispatcher, _, instance_id = await build(fb, api_key="k-123")
            pieces = await collect(dispatcher.dispatch("fake-chat", PAYLOAD, stream=True, input_estimate=9))
            await dispatcher.aclose()
            assert pieces[0] == Delta("", "thinking...")
            assert "".join(p.text for p in pieces if isinstance(p, Delta)) == "hello"
            done = pieces[-1]
            assert isinstance(done, Finished)
            assert (done.finish_reason, done.prompt_tokens, done.completion_tokens) == ("stop", 3, 2)
            assert done.backend_instance_id == instance_id and done.worker_id is None
            sent = fb.requests[-1]
            assert sent["headers"]["x-api-key"] == "k-123"
            body = json.loads(sent["body"])
            assert body["model"] == "fake-chat" and body["stream"] is True and body["temperature"] == 0.1

    asyncio.run(scenario())


def test_non_stream_returns_one_delta_and_usage() -> None:
    async def scenario() -> None:
        with FakeBackend() as fb:
            fb.reasoning = True
            dispatcher, _, _ = await build(fb)
            pieces = await collect(dispatcher.dispatch("fake-chat", PAYLOAD, stream=False))
            await dispatcher.aclose()
            assert pieces[0] == Delta("hello", "thinking...")
            assert pieces[1].completion_tokens == 2

    asyncio.run(scenario())


def test_backend_429_is_passed_with_retry_hint_and_not_counted_by_breaker() -> None:
    async def scenario() -> None:
        with FakeBackend() as fb:
            fb.rate_limit = True
            dispatcher, _, instance_id = await build(fb, failures=1)
            reported: list[Unfinished] = []

            async def on_unfinished(gone: Unfinished) -> None:
                reported.append(gone)

            with pytest.raises(JobFailed) as caught:
                await collect(dispatcher.dispatch("fake-chat", PAYLOAD, stream=True, on_unfinished=on_unfinished))
            assert (caught.value.status_code, caught.value.retry_after) == (429, 7)
            assert reported == [Unfinished(0, 0, None, instance_id)]
            assert dispatcher.available(instance_id) and dispatcher.in_flight(instance_id) == 0
            await dispatcher.aclose()

    asyncio.run(scenario())


def test_concurrency_limit_answers_429_and_slot_is_released() -> None:
    async def scenario() -> None:
        with FakeBackend() as fb:
            dispatcher, _, instance_id = await build(fb, limit=1)
            first = dispatcher.dispatch("fake-chat", PAYLOAD, stream=True)
            await first.__anext__()
            assert dispatcher.in_flight(instance_id) == 1
            with pytest.raises(JobFailed) as caught:
                await collect(dispatcher.dispatch("fake-chat", PAYLOAD, stream=True))
            assert caught.value.status_code == 429 and caught.value.retry_after
            await first.aclose()
            assert dispatcher.in_flight(instance_id) == 0
            assert any(isinstance(p, Finished) for p in await collect(dispatcher.dispatch("fake-chat", PAYLOAD, stream=True)))
            await dispatcher.aclose()

    asyncio.run(scenario())


def test_timeouts_open_breaker_then_model_is_not_available_and_probe_restores() -> None:
    async def scenario() -> None:
        with FakeBackend() as fb:
            fb.delay = 0.6
            dispatcher, registry, instance_id = await build(fb, timeout=0.2, failures=2)
            for _ in range(2):
                with pytest.raises(JobFailed) as caught:
                    await collect(dispatcher.dispatch("fake-chat", PAYLOAD, stream=False))
                assert caught.value.status_code == 504
            assert not dispatcher.available(instance_id)
            assert (await registry.get_instance(instance_id)).state == "unavailable"
            calls = len(fb.requests)
            with pytest.raises(JobFailed) as caught:
                await collect(dispatcher.dispatch("fake-chat", PAYLOAD, stream=False))
            assert (caught.value.status_code, caught.value.code) == (503, "model_not_available")
            assert len(fb.requests) == calls
            fb.delay = 0
            await asyncio.sleep(0.05)
            assert await dispatcher.probe_now() == [instance_id]
            assert dispatcher.available(instance_id)
            assert (await registry.get_instance(instance_id)).state == "available"
            await dispatcher.aclose()

    asyncio.run(scenario())


def test_connection_error_maps_to_502() -> None:
    async def scenario() -> None:
        fb = FakeBackend().start()
        dispatcher, _, _ = await build(fb)
        fb.stop()
        with pytest.raises(JobFailed) as caught:
            await collect(dispatcher.dispatch("fake-chat", PAYLOAD, stream=True))
        assert caught.value.status_code == 502
        await dispatcher.aclose()

    asyncio.run(scenario())


def test_input_above_limit_is_rejected_before_the_backend_is_called() -> None:
    async def scenario() -> None:
        with FakeBackend() as fb:
            dispatcher, _, _ = await build(fb, max_input=100)
            with pytest.raises(JobFailed) as caught:
                await collect(dispatcher.dispatch("fake-chat", PAYLOAD, stream=True, input_estimate=101))
            assert caught.value.status_code == 400 and "SECRET" not in caught.value.message
            assert not [r for r in fb.requests if r["method"] == "POST"]
            await dispatcher.aclose()

    asyncio.run(scenario())


def test_speech_instance_is_not_used_for_chat() -> None:
    async def scenario() -> None:
        with FakeBackend() as fb:
            dispatcher, _, _ = await build(fb, kind="speech")
            with pytest.raises(JobFailed) as caught:
                await collect(dispatcher.dispatch("fake-chat", PAYLOAD, stream=False))
            assert caught.value.status_code == 503
            await dispatcher.aclose()

    asyncio.run(scenario())


def test_provider_records_backend_instance_and_stores_no_text() -> None:
    pytest.importorskip("litellm", reason="gateway package not installed in this environment")
    from litellm.utils import ModelResponse

    from server.provider.provider import PleiadesProvider
    from server.quotas.ledger import MemoryUsageStore, UsageLedger
    from server.quotas.meter import UsageMeter, set_active_meter

    async def multiplier(_model: str) -> float:
        return 1.0

    async def owner(_worker: str) -> None:
        return None

    async def scenario() -> None:
        with FakeBackend() as fb:
            fb.reasoning = True
            dispatcher, _, instance_id = await build(fb)
            store = MemoryUsageStore()
            set_active_meter(UsageMeter(UsageLedger(store), multiplier, owner))
            set_active_dispatcher(dispatcher)
            user = str(uuid.uuid4())
            meta = {"metadata": {"user_api_key_user_id": user}}
            try:
                response = await PleiadesProvider().acompletion(
                    "fake-chat",
                    PAYLOAD["messages"],
                    model_response=ModelResponse(),
                    optional_params={},
                    litellm_params=meta,
                )
                chunks = [
                    c
                    async for c in PleiadesProvider().astreaming(
                        "fake-chat", PAYLOAD["messages"], optional_params={}, litellm_params=meta
                    )
                ]
            finally:
                set_active_dispatcher(None)
                set_active_meter(None)
                await dispatcher.aclose()
            assert response.choices[0].message.content == "hello"
            assert response.choices[0].message.reasoning_content == "thinking..."
            assert chunks
            assert len(store.records) == 2
            for record in store.records:
                assert record.backend_instance_id == instance_id and record.worker_id is None
                assert (record.input_tokens, record.output_tokens) == (3, 2)
                assert "SECRET" not in repr(record) and "hello" not in repr(record)

    asyncio.run(scenario())


# ---- integration additions (task 6.17) ---------------------------------------------------------------------------

IMAGE_PAYLOAD = {
    "messages": [
        {
            "role": "user",
            "content": [
                {"type": "text", "text": "SECRET-OCR-PROMPT"},
                {"type": "image_url", "image_url": {"url": "data:image/png;base64,AAAA"}},
            ],
        }
    ],
    "params": {},
}


def _provider_env():
    """Meter over an in-memory ledger whose open/close calls are recorded in ``events``."""
    from server.quotas.ledger import MemoryUsageStore, UsageLedger
    from server.quotas.meter import UsageMeter, set_active_meter

    async def multiplier(_model: str) -> float:
        return 1.0

    async def owner(_worker: str) -> None:
        return None

    store = MemoryUsageStore()
    meter = UsageMeter(UsageLedger(store), multiplier, owner)
    events: list[str] = []
    for name in ("open", "close", "partial_close", "release"):
        original = getattr(meter, name)

        def wrap(original=original, name=name):
            async def call(*a, **k):
                events.append(name)
                return await original(*a, **k)

            return call

        setattr(meter, name, wrap())
    set_active_meter(meter)
    return store, events


def _reset_active() -> None:
    from server.quotas.meter import set_active_meter

    set_active_dispatcher(None)
    set_active_meter(None)


def test_provider_opens_usage_before_the_backend_call_and_closes_after_the_stream() -> None:
    pytest.importorskip("litellm", reason="gateway package not installed in this environment")
    from server.provider.provider import PleiadesProvider

    async def scenario() -> None:
        with FakeBackend() as fb:
            dispatcher, _, _ = await build(fb)
            store, events = _provider_env()
            set_active_dispatcher(dispatcher)
            seen_at_call: list[list[str]] = []
            original = fb.requests.append
            fb.requests = _Spy(lambda r: seen_at_call.append(list(events)), original)  # type: ignore[assignment]
            meta = {"metadata": {"user_api_key_user_id": str(uuid.uuid4())}}
            try:
                chunks = [
                    c
                    async for c in PleiadesProvider().astreaming(
                        "fake-chat", PAYLOAD["messages"], optional_params={}, litellm_params=meta
                    )
                ]
            finally:
                _reset_active()
                await dispatcher.aclose()
            assert [c for c in chunks if c.get("text")] and chunks[-1]["is_finished"]
            post = [seen for seen in seen_at_call if seen]
            assert post and post[0] == ["open"]
            assert events == ["open", "close"] and len(store.records) == 1

    asyncio.run(scenario())


class _Spy(list):
    def __init__(self, hook, original) -> None:
        super().__init__()
        self._hook = hook
        self._original = original

    def append(self, item) -> None:  # type: ignore[override]
        if item.get("method") == "POST":
            self._hook(item)
        self._original(item)


def test_provider_passes_backend_429_with_retry_after_and_releases_the_reservation() -> None:
    pytest.importorskip("litellm", reason="gateway package not installed in this environment")
    from server.provider.provider import PleiadesProvider

    async def scenario() -> None:
        with FakeBackend() as fb:
            fb.rate_limit = True
            dispatcher, _, instance_id = await build(fb, failures=1)
            store, events = _provider_env()
            set_active_dispatcher(dispatcher)
            meta = {"metadata": {"user_api_key_user_id": str(uuid.uuid4())}}
            try:
                for stream in (True, False):
                    with pytest.raises(Exception) as caught:
                        if stream:
                            _ = [
                                c
                                async for c in PleiadesProvider().astreaming(
                                    "fake-chat", PAYLOAD["messages"], optional_params={}, litellm_params=meta
                                )
                            ]
                        else:
                            from litellm.utils import ModelResponse

                            await PleiadesProvider().acompletion(
                                "fake-chat",
                                PAYLOAD["messages"],
                                model_response=ModelResponse(),
                                optional_params={},
                                litellm_params=meta,
                            )
                    assert caught.value.status_code == 429  # type: ignore[attr-defined]
                    assert caught.value.headers["Retry-After"] == "7"  # type: ignore[attr-defined]
                assert dispatcher.available(instance_id)
            finally:
                _reset_active()
                await dispatcher.aclose()
            assert events == ["open", "release", "open", "release"] and not store.records

    asyncio.run(scenario())


def test_provider_breaker_opens_after_repeated_failures_and_stops_calling_the_backend() -> None:
    pytest.importorskip("litellm", reason="gateway package not installed in this environment")
    from server.provider.provider import PleiadesProvider

    async def scenario() -> None:
        with FakeBackend() as fb:
            fb.fail_status = 500
            dispatcher, registry, instance_id = await build(fb, failures=2)
            _provider_env()
            set_active_dispatcher(dispatcher)
            meta = {"metadata": {"user_api_key_user_id": str(uuid.uuid4())}}

            async def once() -> Any:
                with pytest.raises(Exception) as caught:
                    _ = [
                        c
                        async for c in PleiadesProvider().astreaming(
                            "fake-chat", PAYLOAD["messages"], optional_params={}, litellm_params=meta
                        )
                    ]
                return caught.value

            try:
                await once()
                await once()
                assert not dispatcher.available(instance_id)
                calls = len([r for r in fb.requests if r["method"] == "POST"])
                err = await once()
                assert err.status_code == 503  # type: ignore[attr-defined]
                assert len([r for r in fb.requests if r["method"] == "POST"]) == calls
                fb.fail_status = 0
                await asyncio.sleep(0.05)
                assert await dispatcher.probe_now() == [instance_id]
                assert dispatcher.available(instance_id)
            finally:
                _reset_active()
                await dispatcher.aclose()

    asyncio.run(scenario())


def _trust_env(ca: Any) -> dict[str, str]:
    return {"PLEIADES_TRUST_BUNDLE": str(ca)} if ca else {"PLEIADES_TRUST_BUNDLE": ""}


async def _build_tls(fb: FakeBackend, env: dict[str, str]) -> tuple[BackendDispatcher, str]:
    registry = BackendRegistry(MemoryBackendStore(), seal=lambda k: k.encode(), open_=lambda b: b.decode())
    backend = await registry.create_backend("supplier", "tester")
    instance = await registry.add_instance(backend.id, "chat", fb.base_url, 2, None)
    dispatcher = BackendDispatcher(
        registry,
        MemoryModelLocator({"fake-chat": [instance.id]}),
        settings=DispatcherSettings(failures=3, window_seconds=60, probe_seconds=0.01),
        client_factory=lambda url, key: BackendClient(url, key, env=env),
    )
    return dispatcher, instance.id


def test_https_backend_with_certificate_from_the_trusted_ca_is_served() -> None:
    pytest.importorskip("cryptography")

    async def scenario() -> None:
        with FakeBackend(tls="good") as fb:
            dispatcher, _ = await _build_tls(fb, _trust_env(fb.ca_pem))
            pieces = await collect(dispatcher.dispatch("fake-chat", PAYLOAD, stream=True))
            await dispatcher.aclose()
            assert "".join(p.text for p in pieces if isinstance(p, Delta)) == "hello"
            assert isinstance(pieces[-1], Finished)

    asyncio.run(scenario())


def test_https_backend_with_unknown_ca_or_bad_certificate_is_refused_without_sending_the_prompt() -> None:
    pytest.importorskip("cryptography")

    async def scenario() -> None:
        cases = [("good", lambda fb: _trust_env(None)), ("bad", lambda fb: _trust_env(fb.ca_pem))]
        for tls, env_of in cases:
            with FakeBackend(tls=tls) as fb:
                dispatcher, _ = await _build_tls(fb, env_of(fb))
                with pytest.raises(JobFailed) as caught:
                    await collect(dispatcher.dispatch("fake-chat", PAYLOAD, stream=True))
                assert caught.value.status_code == 502 and "SECRET" not in caught.value.message
                assert not [r for r in fb.requests if r["method"] == "POST"]
                await dispatcher.aclose()
        with FakeBackend(tls="bad") as fb:
            async with BackendClient(fb.base_url, env=_trust_env(None)) as client:
                from server.backends.client import BackendError

                with pytest.raises(BackendError):
                    await client.get_models()

    asyncio.run(scenario())


def test_ocr_instance_forwards_the_image_in_openai_chat_format() -> None:
    async def scenario() -> None:
        with FakeBackend() as fb:
            dispatcher, _, instance_id = await build(fb, kind="ocr", model="fake-ocr")
            pieces = await collect(dispatcher.dispatch("fake-ocr", IMAGE_PAYLOAD, stream=False))
            await dispatcher.aclose()
            assert isinstance(pieces[-1], Finished) and pieces[-1].backend_instance_id == instance_id
            sent = fb.requests[-1]
            assert sent["path"].endswith("/chat/completions")
            body = json.loads(sent["body"])
            parts = body["messages"][0]["content"]
            assert body["model"] == "fake-ocr"
            assert parts[1] == {"type": "image_url", "image_url": {"url": "data:image/png;base64,AAAA"}}

    asyncio.run(scenario())


def test_ocr_request_above_max_input_is_rejected_before_the_backend_is_called() -> None:
    async def scenario() -> None:
        with FakeBackend() as fb:
            dispatcher, _, _ = await build(fb, kind="ocr", model="fake-ocr", max_input=50)
            with pytest.raises(JobFailed) as caught:
                await collect(dispatcher.dispatch("fake-ocr", IMAGE_PAYLOAD, stream=False, input_estimate=51))
            assert caught.value.status_code == 400 and "SECRET" not in caught.value.message
            assert not [r for r in fb.requests if r["method"] == "POST"]
            await dispatcher.aclose()

    asyncio.run(scenario())


def test_provider_ocr_request_keeps_the_image_part_and_stores_no_text() -> None:
    pytest.importorskip("litellm", reason="gateway package not installed in this environment")
    from litellm.utils import ModelResponse

    from server.provider.provider import PleiadesProvider

    async def scenario() -> None:
        with FakeBackend() as fb:
            dispatcher, registry, instance_id = await build(fb, kind="ocr", model="fake-ocr")
            store, _ = _provider_env()
            set_active_dispatcher(dispatcher)
            meta = {"metadata": {"user_api_key_user_id": str(uuid.uuid4())}}
            try:
                await PleiadesProvider().acompletion(
                    "fake-ocr",
                    IMAGE_PAYLOAD["messages"],
                    model_response=ModelResponse(),
                    optional_params={},
                    litellm_params=meta,
                )
            finally:
                _reset_active()
                await dispatcher.aclose()
            body = json.loads(fb.requests[-1]["body"])
            assert body["messages"][0]["content"][1]["type"] == "image_url"
            assert len(store.records) == 1 and store.records[0].backend_instance_id == instance_id
            stored = repr(store.records) + repr(await registry.get_instance(instance_id))
            assert "SECRET" not in stored and "AAAA" not in stored and "hello" not in stored

    asyncio.run(scenario())
