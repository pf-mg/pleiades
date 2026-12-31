"""Transcription route: auth, forwarding to a speech instance, metering and the 503 without an instance."""
from __future__ import annotations

import asyncio
from types import SimpleNamespace
from typing import Any

import httpx
from starlette.applications import Starlette

from server.app import route_class
from server.auth.key_status import AuthError
from server.backends.dispatcher import BackendDispatcher, DispatcherSettings, MemoryModelLocator
from server.backends.registry import BackendRegistry, MemoryBackendStore
from server.backends.transcribe import TranscriptionRouteMiddleware, build_multipart, parse_multipart, Part
from server.quotas.admission import REJECT, Admission
from tests.server.fixtures.fake_backend import FakeBackend

USER = "11111111-1111-4111-8111-111111111111"
PATH = "/v1/audio/transcriptions"


class Meter:
    def __init__(self) -> None:
        self.closed: list[tuple[tuple, dict]] = []
        self.released = 0

    async def open(self, requested: str, model: str, reservation_id: Any = None, prompt_estimate: int = 0) -> str:
        return "ticket"

    async def close(self, *args: Any, **kwargs: Any) -> float:
        self.closed.append((args, kwargs))
        return 0.0

    async def release(self, ticket: Any) -> bool:
        self.released += 1
        return True


async def authenticate(request: Any, key: str) -> Any:
    if key != "Bearer good":
        raise AuthError("invalid_token")
    return SimpleNamespace(user_id=USER, user_email="label")


async def make_dispatcher(fb: FakeBackend | None, kind: str = "speech") -> BackendDispatcher:
    registry = BackendRegistry(MemoryBackendStore(), seal=lambda k: k.encode(), open_=lambda b: b.decode())
    models: dict[str, list[str]] = {}
    if fb is not None:
        backend = await registry.create_backend("supplier", "tester")
        instance = await registry.add_instance(backend.id, kind, fb.base_url, 2, None)
        models["fake-whisper"] = [instance.id]
    return BackendDispatcher(registry, MemoryModelLocator(models), settings=DispatcherSettings())


async def call(fb: FakeBackend | None, meter: Any, *, kind: str = "speech", headers: dict | None = None, data: dict | None = None,
               size: int = 2000, admission: Any = None, max_bytes: int | None = None, content: bytes | None = None) -> httpx.Response:
    dispatcher = await make_dispatcher(fb, kind)
    app = TranscriptionRouteMiddleware(
        Starlette(), authenticate, dispatcher=dispatcher, admission=admission, meter=meter, max_bytes=max_bytes
    )
    try:
        async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url="http://test") as client:
            auth = {"authorization": "Bearer good", **(headers or {})}
            if content is not None:
                return await client.post(PATH, content=content, headers=auth)
            files = {"file": ("clip.wav", b"\0" * size, "audio/wav")}
            return await client.post(PATH, data={"model": "fake-whisper", **(data or {})}, files=files, headers=auth)
    finally:
        await dispatcher.aclose()


def posted(fb: FakeBackend) -> list[dict]:
    return [r for r in fb.requests if r["method"] == "POST"]


def test_route_class_is_client_only() -> None:
    assert route_class(PATH, "POST") == "client"
    assert route_class(PATH, "GET") == "admin"


def test_forwards_and_meters_audio_seconds() -> None:
    meter = Meter()
    with FakeBackend() as fb:
        response = asyncio.run(call(fb, meter, data={"language": "pt"}))
        sent = posted(fb)[0]
    assert response.status_code == 200 and response.json() == {"text": "fake transcript"}
    assert sent["multipart"]["fields"]["response_format"] == "verbose_json"
    assert sent["multipart"]["fields"]["language"] == "pt"
    assert sent["multipart"]["file"] == {"name": "file", "filename": "clip.wav", "size": 2000}
    args, kwargs = meter.closed[0]
    assert kwargs["user_id"] == USER and kwargs["backend_instance_id"] and args[4] == 0
    assert kwargs["audio_seconds"] is not None and args[3] >= 0


def test_requires_authentication() -> None:
    response = asyncio.run(call(None, Meter(), headers={"authorization": "Bearer bad"}))
    assert response.status_code == 401


def test_no_speech_instance_answers_503_model_not_available() -> None:
    meter = Meter()
    with FakeBackend() as fb:
        response = asyncio.run(call(fb, meter, kind="chat"))
        assert not posted(fb)
    assert response.status_code == 503 and response.json()["error"] == "model_not_available"
    assert meter.released == 1 and not meter.closed


def test_rejects_file_above_limit_before_calling_backend() -> None:
    with FakeBackend() as fb:
        response = asyncio.run(call(fb, Meter(), size=5000, max_bytes=1000))
        assert not posted(fb)
    assert response.status_code == 413


def test_quota_rejection_answers_429_without_calling_backend() -> None:
    class Rejecting:
        async def decide(self, *args: Any, **kwargs: Any) -> Admission:
            return Admission(REJECT, 0, retry_after=60)

    with FakeBackend() as fb:
        response = asyncio.run(call(fb, Meter(), admission=Rejecting()))
        assert not posted(fb)
    assert response.status_code == 429 and response.headers["retry-after"] == "60"


def test_requires_multipart() -> None:
    response = asyncio.run(call(None, Meter(), content=b"{}", headers={"content-type": "application/json"}))
    assert response.status_code == 400


def test_multipart_round_trip() -> None:
    parts = [Part("model", b"m"), Part("file", b"\r\n--x\x00\xff", "a.wav", "audio/wav")]
    body, content_type = build_multipart(parts)
    assert parse_multipart(body, content_type) == parts

def test_meters_weighted_tokens_from_reported_duration(monkeypatch) -> None:
    monkeypatch.setenv("PLEIADES_STT_TOKENS_PER_SECOND", "4")
    meter = Meter()
    with FakeBackend() as fb:
        fb.transcript_extra = {"duration": 12.5}
        # The file is 2000 bytes: the size estimate would differ from the reported duration.
        response = asyncio.run(call(fb, meter, size=2000))
    assert response.status_code == 200
    args, kwargs = meter.closed[0]
    assert kwargs["audio_seconds"] == 12.5 and args[3] == 50


def test_meters_from_last_segment_when_duration_is_missing(monkeypatch) -> None:
    monkeypatch.setenv("PLEIADES_STT_TOKENS_PER_SECOND", "10")
    meter = Meter()
    with FakeBackend() as fb:
        fb.transcript_extra = {"segments": [{"start": 0, "end": 1.5}, {"start": 1.5, "end": 3.0}]}
        asyncio.run(call(fb, meter))
    args, kwargs = meter.closed[0]
    assert kwargs["audio_seconds"] == 3.0 and args[3] == 30


def test_backend_failure_releases_the_reservation_and_meters_nothing() -> None:
    meter = Meter()
    with FakeBackend() as fb:
        fb.fail_status = 500
        response = asyncio.run(call(fb, meter))
    assert response.status_code >= 500
    assert meter.released == 1 and not meter.closed


def test_audio_and_transcript_are_not_written_to_disk_or_logged(tmp_path, monkeypatch, caplog) -> None:
    import tempfile

    monkeypatch.setattr(tempfile, "tempdir", str(tmp_path))
    monkeypatch.chdir(tmp_path)
    with FakeBackend() as fb, caplog.at_level("DEBUG"):
        response = asyncio.run(call(fb, Meter()))
    assert response.status_code == 200
    assert list(tmp_path.iterdir()) == []
    assert "fake transcript" not in caplog.text
    assert response.headers["cache-control"] == "no-store"


def test_route_is_absent_on_the_worker_and_admin_listeners() -> None:
    from server.app import PortRoutingMiddleware

    ports = {9101: "client", 9102: "worker", 9103: "admin"}

    async def run(fb: FakeBackend) -> dict[int, int]:
        dispatcher = await make_dispatcher(fb)
        inner = TranscriptionRouteMiddleware(Starlette(), authenticate, dispatcher=dispatcher, meter=Meter())
        app = PortRoutingMiddleware(inner, ports)
        statuses: dict[int, int] = {}
        try:
            for port in ports:
                async with httpx.AsyncClient(transport=httpx.ASGITransport(app=app), base_url=f"http://test:{port}") as client:
                    files = {"file": ("clip.wav", b"\0" * 100, "audio/wav")}
                    r = await client.post(PATH, data={"model": "fake-whisper"}, files=files, headers={"authorization": "Bearer good"})
                    statuses[port] = r.status_code
        finally:
            await dispatcher.aclose()
        return statuses

    with FakeBackend() as fb:
        statuses = asyncio.run(run(fb))
        assert len(posted(fb)) == 1
    assert statuses == {9101: 200, 9102: 404, 9103: 404}
