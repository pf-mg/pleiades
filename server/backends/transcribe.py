"""``POST /v1/audio/transcriptions`` on the client listener (requirement 20).

A pure ASGI middleware, registered ahead of the LiteLLM route of the same path so that this handler answers. It

* authenticates the caller (the same ``authenticate`` as the other client routes; the User_Id is the quota subject);
* rejects an audio file above ``PLEIADES_STT_MAX_BYTES`` before any backend is called;
* asks quota admission with the Weighted_Tokens estimated from the file size (``transcribe_meter``);
* forwards the multipart body to an available ``speech`` Backend_Instance (``BackendDispatcher.transcribe``),
  always asking the backend for ``verbose_json`` and reducing the answer to the format the client asked;
* settles the usage with the ``duration`` the backend reported (``usage.audio_seconds``);
* answers 503 ``model_not_available`` when no speech instance is available.

The audio and the transcript live in memory for the length of the request. They are never written to disk, stored or
logged. The module does not import the gateway.
"""

from __future__ import annotations

import logging
import math
import os
import uuid
from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
from email.parser import BytesParser
from email.policy import HTTP as _HTTP_POLICY
from typing import Any, Optional

from server.backends.dispatcher import active_dispatcher
from server.backends.limits import InputTooLargeError, enforce_audio_bytes
from server.backends.transcribe_meter import estimate_weighted_tokens, seconds_to_weighted_tokens
from server.errors import error_body
from server.observability.metrics import record_error
from server.provider.broker import JobFailed
from server.quotas.admission import REJECT, active_admission
from server.quotas.meter import active_meter
from server.quotas.reservations import TOO_MANY_REQUESTS

logger = logging.getLogger(__name__)

PATH = "/v1/audio/transcriptions"
DEFAULT_MAX_BYTES = 25 * 1024 * 1024
# Room for the multipart framing and the text fields around the file.
FRAMING_BYTES = 64 * 1024
BACKEND_FORMAT = "verbose_json"
FORMATS = frozenset({"json", "text", "srt", "vtt", "verbose_json"})
Authenticate = Callable[[Any, str], Awaitable[Any]]


def max_audio_bytes(env: Optional[Mapping[str, str]] = None) -> int:
    env = os.environ if env is None else env
    try:
        value = int(env.get("PLEIADES_STT_MAX_BYTES") or DEFAULT_MAX_BYTES)
    except ValueError:
        return DEFAULT_MAX_BYTES
    return value if value > 0 else DEFAULT_MAX_BYTES


@dataclass(frozen=True)
class Part:
    name: str
    data: bytes
    filename: Optional[str] = None
    content_type: Optional[str] = None


def parse_multipart(body: bytes, content_type: str) -> list[Part]:
    """The parts of a ``multipart/form-data`` body. Raises ``ValueError`` when it is not one."""
    message = BytesParser(policy=_HTTP_POLICY).parsebytes(b"Content-Type: " + content_type.encode("latin-1", "replace") + b"\r\n\r\n" + body)
    if message.get_content_type() != "multipart/form-data" or not message.is_multipart():
        raise ValueError("not multipart/form-data")
    parts: list[Part] = []
    for item in message.iter_parts():
        name = item.get_param("name", header="content-disposition")
        if not isinstance(name, str) or not name:
            continue
        filename = item.get_filename()
        data = item.get_payload(decode=True) or b""
        parts.append(Part(name, data, filename, item.get_content_type() if filename is not None else None))
    return parts


def _quoted(value: str) -> bytes:
    return value.replace("\r", "").replace("\n", "").replace('"', "%22").encode("utf-8")


def build_multipart(parts: list[Part]) -> tuple[bytes, str]:
    """A ``multipart/form-data`` body and its ``Content-Type`` header value."""
    boundary = "pleiades-" + uuid.uuid4().hex
    out = bytearray()
    for part in parts:
        out += b"--" + boundary.encode() + b"\r\n"
        out += b'Content-Disposition: form-data; name="' + _quoted(part.name) + b'"'
        if part.filename is not None:
            out += b'; filename="' + _quoted(part.filename) + b'"'
        out += b"\r\n"
        if part.filename is not None:
            out += b"Content-Type: " + (part.content_type or "application/octet-stream").encode("ascii", "replace") + b"\r\n"
        out += b"\r\n" + part.data + b"\r\n"
    out += b"--" + boundary.encode() + b"--\r\n"
    return bytes(out), f"multipart/form-data; boundary={boundary}"


def field(parts: list[Part], name: str) -> Optional[str]:
    for part in parts:
        if part.name == name and part.filename is None:
            return part.data.decode("utf-8", "replace").strip()
    return None


def audio_of(parts: list[Part]) -> Optional[Part]:
    return next((p for p in parts if p.name == "file" and p.filename is not None), None)


def backend_parts(parts: list[Part]) -> list[Part]:
    """The parts to send: the client's, with ``response_format`` forced to ``verbose_json``."""
    kept = [p for p in parts if not (p.name == "response_format" and p.filename is None)]
    return [*kept, Part("response_format", BACKEND_FORMAT.encode())]


def duration_of(result: Mapping[str, Any]) -> Optional[float]:
    """Seconds of audio the backend reports: ``duration``, else the end of the last segment."""
    value = result.get("duration")
    if isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value) and value >= 0:
        return float(value)
    segments = result.get("segments")
    if isinstance(segments, list):
        ends = [s.get("end") for s in segments if isinstance(s, Mapping) and isinstance(s.get("end"), (int, float))]
        if ends:
            return max(0.0, float(max(ends)))
    return None


def _stamp(seconds: float, comma: bool) -> str:
    millis = int(round(max(0.0, seconds) * 1000))
    hours, rest = divmod(millis, 3_600_000)
    minutes, rest = divmod(rest, 60_000)
    secs, ms = divmod(rest, 1000)
    return f"{hours:02d}:{minutes:02d}:{secs:02d}{',' if comma else '.'}{ms:03d}"


def subtitles(result: Mapping[str, Any], vtt: bool) -> str:
    cues: list[str] = []
    segments = result.get("segments")
    for index, seg in enumerate(segments if isinstance(segments, list) else [], start=1):
        if not isinstance(seg, Mapping):
            continue
        start, end = float(seg.get("start") or 0), float(seg.get("end") or 0)
        line = f"{_stamp(start, not vtt)} --> {_stamp(end, not vtt)}\n{str(seg.get('text') or '').strip()}\n"
        cues.append(line if vtt else f"{index}\n{line}")
    return ("WEBVTT\n\n" if vtt else "") + "\n".join(cues)


def _text_of(result: Mapping[str, Any]) -> str:
    text = result.get("text")
    return text if isinstance(text, str) else ""


def reduce_result(result: Mapping[str, Any], response_format: str) -> Any:
    """The client response for ``response_format``: a ``JSONResponse`` or a ``PlainTextResponse``."""
    from starlette.responses import JSONResponse, PlainTextResponse  # noqa: PLC0415

    if response_format == "verbose_json":
        return JSONResponse(dict(result), headers={"cache-control": "no-store"})
    if response_format == "text":
        return PlainTextResponse(_text_of(result), headers={"cache-control": "no-store"})
    if response_format in ("srt", "vtt"):
        media = "text/vtt" if response_format == "vtt" else "text/plain"
        return PlainTextResponse(subtitles(result, response_format == "vtt"), media_type=media, headers={"cache-control": "no-store"})
    return JSONResponse({"text": _text_of(result)}, headers={"cache-control": "no-store"})


def _error(code: str, message: str, status: int, headers: Optional[Mapping[str, str]] = None) -> Any:
    from starlette.responses import JSONResponse  # noqa: PLC0415

    record_error(code)
    return JSONResponse(error_body(code, message, chat=False), status_code=status, headers=dict(headers) if headers else None)


class TranscriptionRouteMiddleware:
    """Answers ``POST /v1/audio/transcriptions``. Any other request goes on to the next application."""

    def __init__(
        self,
        app: Any,
        authenticate: Authenticate,
        *,
        dispatcher: Optional[Any] = None,
        admission: Optional[Any] = None,
        meter: Optional[Any] = None,
        max_bytes: Optional[int] = None,
    ) -> None:
        self.app = app
        self.authenticate = authenticate
        self._dispatcher = dispatcher
        self._admission = admission
        self._meter = meter
        self._max_bytes = max_bytes

    async def __call__(self, scope: dict, receive: Callable, send: Callable) -> None:
        if scope["type"] != "http" or scope.get("method") != "POST" or scope.get("path") != PATH:
            await self.app(scope, receive, send)
            return
        try:
            response = await self._handle(scope, receive)
        except Exception:  # noqa: BLE001 - nothing of the audio or the transcript may reach the log
            logger.error("transcription failed", exc_info=False)
            response = _error("internal_error", "Internal server error.", 500)
        await response(scope, receive, send)

    async def _handle(self, scope: dict, receive: Callable) -> Any:
        from starlette.requests import Request  # noqa: PLC0415

        from server.auth.key_status import AuthError  # noqa: PLC0415

        request = Request(scope, receive)
        try:
            key = request.headers.get("authorization") or request.headers.get("x-api-key") or ""
            token = await self.authenticate(request, key)
            user_id = getattr(token, "user_id", None) or ""
            if not user_id:
                raise AuthError("invalid_token")
        except AuthError as error:
            return _error(error.code, error.message, error.status_code)
        content_type = request.headers.get("content-type", "")
        if not content_type.lower().startswith("multipart/form-data"):
            return _error("invalid_request", "A multipart/form-data body is required.", 400)
        limit = self._max_bytes or max_audio_bytes()
        declared = request.headers.get("content-length", "")
        if declared.isdigit() and int(declared) > limit + FRAMING_BYTES:
            return _error("payload_too_large", "The audio file is above the size limit.", 413)
        body = bytearray()
        async for chunk in request.stream():
            body += chunk
            if len(body) > limit + FRAMING_BYTES:
                return _error("payload_too_large", "The audio file is above the size limit.", 413)
        try:
            parts = parse_multipart(bytes(body), content_type)
        except ValueError:
            return _error("invalid_request", "The multipart body is not valid.", 400)
        finally:
            del body
        audio = audio_of(parts)
        model = field(parts, "model")
        if audio is None:
            return _error("invalid_request", "The 'file' part is required.", 400)
        if not model:
            return _error("missing_model", "The 'model' field is required.", 400)
        response_format = (field(parts, "response_format") or "json").lower()
        if response_format not in FORMATS:
            return _error("invalid_request", "Unsupported response_format.", 400)
        try:
            enforce_audio_bytes(len(audio.data), limit)
        except InputTooLargeError:
            return _error("payload_too_large", "The audio file is above the size limit.", 413)
        return await self._transcribe(request, token, user_id, model, parts, len(audio.data), response_format)

    async def _transcribe(
        self, request: Any, token: Any, user_id: str, model: str, parts: list[Part], size: int, response_format: str
    ) -> Any:
        dispatcher = self._dispatcher if self._dispatcher is not None else active_dispatcher()
        if dispatcher is None:
            return _error("model_not_available", "No backend is available for this model.", 503)
        admission_service = self._admission if self._admission is not None else active_admission()
        meter = self._meter if self._meter is not None else active_meter()
        reservation_id: Optional[int] = None
        if admission_service is not None:
            try:
                admission = await admission_service.decide(user_id, model, token_estimate=estimate_weighted_tokens(size))
            except Exception:  # noqa: BLE001 - without a reservation the request is not admitted
                logger.exception("admission could not be decided")
                return _error("service_unavailable", "The quota service is unavailable.", 503)
            if admission.kind == TOO_MANY_REQUESTS:
                return _error(
                    "too_many_requests",
                    "Too many requests are in flight for this account.",
                    429,
                    {"Retry-After": str(admission.retry_after)},
                )
            if admission.kind == REJECT:
                return _error(
                    "quota_exceeded", "The usage quota is exhausted.", 429, {"Retry-After": str(admission.retry_after)}
                )
            reservation_id = admission.reservation_id
        ticket = await meter.open(model, model, reservation_id) if meter is not None else None
        body, content_type = build_multipart(backend_parts(parts))
        try:
            result, instance_id = await dispatcher.transcribe(model, body, content_type)
        except JobFailed as exc:
            if meter is not None and ticket is not None:
                await meter.release(ticket)
            headers = {"Retry-After": str(exc.retry_after)} if exc.retry_after is not None else None
            return _error(exc.code, exc.message, exc.status_code, headers)
        except BaseException:
            if meter is not None and ticket is not None:
                await meter.release(ticket)
            raise
        seconds = duration_of(result)
        if seconds is None:
            # The backend gave no duration: charge the estimate the admission held, never less than nothing.
            seconds = size / max(1.0, _bytes_per_second())
        if meter is not None and ticket is not None:
            await meter.close(
                ticket,
                getattr(token, "user_email", None) or "",
                None,
                seconds_to_weighted_tokens(seconds),
                0,
                user_id=user_id,
                backend_instance_id=instance_id,
                audio_seconds=seconds,
            )
        return reduce_result(result, response_format)


def _bytes_per_second() -> float:
    from server.backends.transcribe_meter import min_bytes_per_second  # noqa: PLC0415

    return min_bytes_per_second()


__all__ = ["PATH", "TranscriptionRouteMiddleware", "max_audio_bytes"]
