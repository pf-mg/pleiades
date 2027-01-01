"""``pleiades`` provider registered in ``litellm_settings.custom_provider_map``.

The router only accepts ``pleiades/<model>`` entries (written by ``ModelCatalog.sync``) when this provider
is registered. A chat request becomes a job in the queue and ``JobBroker`` returns what the worker generates.
``astreaming`` yields ``GenericStreamingChunk`` pieces as the worker sends them, then one final piece with
``finish_reason`` and the real token usage. ``acompletion`` collects the same pieces into one response, with
``reasoning_content`` when the runtime produced it.

``server.app`` calls ``configure`` once the queue and the hub exist. Before that, or without a database, a
chat request fails with 503 instead of hanging. If the client closes the connection, the generator is closed
and the broker cancels the job on the worker.
"""

from __future__ import annotations

from typing import Any, AsyncIterator, Mapping, Optional, Sequence

from litellm.llms.custom_llm import CustomLLM, CustomLLMError
from litellm.types.utils import Delta as StreamDelta
from litellm.types.utils import (
    ChatCompletionMessageToolCall,
    GenericStreamingChunk,
    ModelResponseStream,
    StreamingChoices,
    Usage,
)
from litellm.utils import ModelResponse

from server.backends.dispatcher import active_dispatcher
from server.errors import PLEIADES_CODE_FIELD
from server.provider.auto_router import REQUESTED_MODEL_KEY
from server.provider.broker import Delta, Finished, JobFailed, OnUnfinished, Unfinished, active_broker
from server.quotas.admission import PRIORITY_KEY, RESERVATION_KEY, RETRY_AFTER_KEY, WAIT_KEY
from server.quotas.meter import Ticket, active_meter, remember_weighted
from server.quotas.reservations import canonical_user_id, prompt_token_estimate
from server.scheduler.queue import real_model

PASSED_PARAMS = (
    "temperature",
    "top_p",
    "max_tokens",
    "max_completion_tokens",
    "stop",
    "seed",
    "presence_penalty",
    "frequency_penalty",
    "response_format",
    "tools",
    "tool_choice",
    "reasoning_effort",
    "chat_template_kwargs",
)

_USER_ID_KEYS = ("user_api_key_user_id", "user_api_key_end_user_id")
_EMAIL_KEY = "user_api_key_user_email"


class ProviderNotReady(CustomLLMError):
    def __init__(self) -> None:
        super().__init__(503, "The Pleiades job queue is not available.")


def requester_subject(
    litellm_params: Optional[Mapping[str, Any]], optional_params: Mapping[str, Any]
) -> tuple[str, str]:
    """``(user_id, email)`` of the caller.

    ``user_id`` is the quota subject and the key the queue uses to match a person's own worker (canonical UUID,
    ``""`` when the token has none). ``email`` is a label for reports; ``""`` when unknown. The client-supplied
    ``user`` parameter can only fill the label, never the User_Id.
    """
    user_id = email = ""
    for source in ("metadata", "litellm_metadata"):
        metadata = (litellm_params or {}).get(source) or {}
        for key in _USER_ID_KEYS:
            value = metadata.get(key)
            if not user_id and isinstance(value, str) and value:
                try:
                    user_id = canonical_user_id(value)
                except ValueError:
                    continue
        value = metadata.get(_EMAIL_KEY)
        if not email and isinstance(value, str) and value:
            email = value
    if not email:
        user = optional_params.get("user")
        email = user if isinstance(user, str) else ""
    return user_id, email


def reservation_id_of(litellm_params: Optional[Mapping[str, Any]]) -> Optional[int]:
    """The reservation the admission hook wrote to the request metadata, or ``None`` (no quota consumed)."""
    for source in ("metadata", "litellm_metadata"):
        value = ((litellm_params or {}).get(source) or {}).get(RESERVATION_KEY)
        if isinstance(value, int) and not isinstance(value, bool):
            return value
    return None


def requested_model(litellm_params: Optional[Mapping[str, Any]], model: str) -> str:
    for source in ("metadata", "litellm_metadata"):
        value = ((litellm_params or {}).get(source) or {}).get(REQUESTED_MODEL_KEY)
        if isinstance(value, str) and value:
            return value
    return model


def flatten_text_parts(message: Any) -> Any:
    """Turn ``content: [{"type": "text", ...}, ...]`` into one string.

    Clients such as the Rocket engine send a user message with several text parts as an array. Ollama's
    ``/api/chat`` accepts only a string and answers 400, which reached the client as "Internal server error".
    A message with any non-text part (image, audio) is left as it is.
    """
    if not isinstance(message, Mapping):
        return message
    content = message.get("content")
    if not isinstance(content, list) or not content:
        return message
    texts: list[str] = []
    for part in content:
        if isinstance(part, str):
            texts.append(part)
        elif isinstance(part, Mapping) and part.get("type") == "text" and isinstance(part.get("text"), str):
            texts.append(part["text"])
        else:
            return message
    return {**message, "content": "".join(texts)}


def build_payload(messages: Sequence[Any], optional_params: Mapping[str, Any]) -> dict[str, Any]:
    return {
        "messages": [flatten_text_parts(m) for m in messages],
        "params": {k: optional_params[k] for k in PASSED_PARAMS if optional_params.get(k) is not None},
    }


def _usage_block(done: Finished, weighted: Optional[float] = None) -> dict[str, Any]:
    block: dict[str, Any] = {
        "prompt_tokens": done.prompt_tokens,
        "completion_tokens": done.completion_tokens,
        "total_tokens": done.prompt_tokens + done.completion_tokens,
    }
    if weighted is not None:
        block["pleiades"] = {"weighted_tokens": weighted}
    return block


async def _open_ticket(
    requested: str, model: str, reservation_id: Optional[int] = None, prompt_estimate: int = 0
) -> Optional[Ticket]:
    meter = active_meter()
    return await meter.open(requested, model, reservation_id, prompt_estimate) if meter is not None else None


async def _weighted(ticket: Optional[Ticket], email: str, done: Finished, user_id: str = "") -> Optional[float]:
    """Settle with the real token counts. The figure returned is the real one, whatever the reservation held."""
    meter = active_meter()
    if meter is None or ticket is None:
        return None
    return await meter.close(
        ticket,
        email,
        done.worker_id,
        done.prompt_tokens,
        done.completion_tokens,
        user_id=user_id or None,
        text_bytes=done.text_bytes,
        reasoning_bytes=done.reasoning_bytes,
        **_backend_kwargs(done.backend_instance_id),
    )


def _backend_kwargs(backend_instance_id: Optional[str]) -> dict[str, Any]:
    """``backend_instance_id`` for the usage row, passed only for a backend request."""
    return {"backend_instance_id": backend_instance_id} if backend_instance_id else {}


async def _release(ticket: Optional[Ticket]) -> None:
    meter = active_meter()
    if meter is not None and ticket is not None:
        await meter.release(ticket)


def _unfinished_handler(ticket: Optional[Ticket], user_id: str, email: str) -> Optional[OnUnfinished]:
    """What the broker calls when the request ends before ``Finished``.

    Output was produced: charge the Partial_Charge. Nothing was produced: give the reservation back.
    """
    if ticket is None:
        return None

    async def handle(gone: Unfinished) -> None:
        meter = active_meter()
        if meter is None:
            return
        if gone.chunks > 0:
            await meter.partial_close(
                ticket,
                email,
                gone.worker_id,
                gone.text_bytes,
                user_id=user_id or None,
                **_backend_kwargs(gone.backend_instance_id),
            )
        else:
            await meter.release(ticket)

    return handle


class CodedError(CustomLLMError):
    """A provider error that carries its Pleiades code as data, so the error handler does not parse the message.

    The gateway copies ``body["provider_specific_fields"]`` of a provider error to the proxy exception it raises.
    """

    def __init__(self, status_code: int, message: str, code: str) -> None:
        super().__init__(status_code, message)
        self.body = {"message": message, "provider_specific_fields": {PLEIADES_CODE_FIELD: code}}


class RetryableError(CodedError):
    """A coded provider error that tells the client when to retry (``Retry-After``)."""

    def __init__(self, status_code: int, message: str, code: str, retry_after: int) -> None:
        super().__init__(status_code, message, code)
        self.headers = {"Retry-After": str(retry_after)}


def _public_error(exc: JobFailed) -> CustomLLMError:
    message = exc.message
    if exc.retry_after is not None:
        return RetryableError(exc.status_code, message, exc.code, exc.retry_after)
    return CodedError(exc.status_code, message, exc.code)


def admission_of(litellm_params: Optional[Mapping[str, Any]]) -> dict[str, Any]:
    """Priority and wait limit the admission hook put in the request metadata."""
    found: dict[str, Any] = {}
    for source in ("metadata", "litellm_metadata"):
        metadata = (litellm_params or {}).get(source) or {}
        for key, name in ((PRIORITY_KEY, "priority"), (WAIT_KEY, "wait_seconds"), (RETRY_AFTER_KEY, "retry_after")):
            if name not in found and metadata.get(key) is not None:
                found[name] = metadata[key]
    return found


class PleiadesProvider(CustomLLM):
    def _pieces(
        self,
        model: str,
        messages: Sequence[Any],
        litellm_params: Optional[Mapping[str, Any]],
        optional_params: Mapping[str, Any],
        stream: bool,
        user_id: str,
        on_unfinished: Optional[OnUnfinished] = None,
    ) -> AsyncIterator[Delta | Finished]:
        broker = active_broker()
        if broker is None:
            raise ProviderNotReady()
        return broker.submit(
            user_id,
            model,
            build_payload(messages, optional_params),
            stream=stream,
            on_unfinished=on_unfinished,
            **admission_of(litellm_params),
        )

    async def _begin(
        self,
        model: str,
        messages: Sequence[Any],
        litellm_params: Optional[Mapping[str, Any]],
        optional_params: Mapping[str, Any],
        stream: bool,
    ) -> tuple[str, str, Optional[Ticket], AsyncIterator[Delta | Finished]]:
        """Open the usage ticket (carrying the admission reservation) and start the job."""
        user_id, email = requester_subject(litellm_params, optional_params)
        ticket = await _open_ticket(
            requested_model(litellm_params, model),
            real_model(model),
            reservation_id_of(litellm_params),
            prompt_token_estimate(messages, optional_params.get("tools")),
        )
        try:
            dispatcher = active_dispatcher()
            if dispatcher is not None and await dispatcher.owns(real_model(model)):
                # An External_Backend model: the auth, admission and usage hooks already ran. The text goes to the
                # instance and back to the client; nothing of it is stored.
                pieces = dispatcher.dispatch(
                    real_model(model),
                    build_payload(messages, optional_params),
                    stream=stream,
                    input_estimate=prompt_token_estimate(messages, optional_params.get("tools")),
                    on_unfinished=_unfinished_handler(ticket, user_id, email),
                )
                return user_id, email, ticket, pieces
            # The queue matches the requester with ``owner_user_id`` of a worker, never by e-mail. A request without
            # a ``user_id`` matches no worker.
            pieces = self._pieces(
                model,
                messages,
                litellm_params,
                optional_params,
                stream,
                user_id or "unknown",
                on_unfinished=_unfinished_handler(ticket, user_id, email),
            )
        except Exception:
            await _release(ticket)
            raise
        return user_id, email, ticket, pieces

    async def astreaming(  # type: ignore[override]
        self,
        model: str,
        messages: Sequence[Any],
        *args: Any,
        optional_params: Mapping[str, Any],
        litellm_params: Optional[Mapping[str, Any]] = None,
        **kwargs: Any,
    ) -> AsyncIterator[GenericStreamingChunk | ModelResponseStream]:
        user_id, email, ticket, pieces = await self._begin(model, messages, litellm_params, optional_params, True)
        try:
            async for piece in pieces:
                if isinstance(piece, Finished):
                    weighted = await _weighted(ticket, email, piece, user_id)
                    if weighted is not None:
                        remember_weighted((litellm_params or {}).get("litellm_call_id"), weighted)
                    yield GenericStreamingChunk(
                        text="",
                        is_finished=True,
                        finish_reason=piece.finish_reason,
                        usage=_usage_block(piece),  # type: ignore[typeddict-item]
                        index=0,
                    )
                    return
                if piece.reasoning or piece.tool_calls:
                    yield ModelResponseStream(
                        choices=[
                            StreamingChoices(
                                index=0,
                                delta=StreamDelta(
                                    content=piece.text or None,
                                    reasoning_content=piece.reasoning or None,
                                    tool_calls=list(piece.tool_calls) or None,
                                ),
                            )
                        ]
                    )
                else:
                    yield GenericStreamingChunk(text=piece.text, is_finished=False, finish_reason="", usage=None, index=0)
        except JobFailed as exc:
            raise _public_error(exc) from exc
        finally:
            await pieces.aclose()  # type: ignore[attr-defined]

    async def acompletion(  # type: ignore[override]
        self,
        model: str,
        messages: Sequence[Any],
        *args: Any,
        model_response: ModelResponse,
        optional_params: Mapping[str, Any],
        litellm_params: Optional[Mapping[str, Any]] = None,
        **kwargs: Any,
    ) -> ModelResponse:
        user_id, email, ticket, pieces = await self._begin(model, messages, litellm_params, optional_params, False)
        text: list[str] = []
        reasoning: list[str] = []
        tool_calls: list[dict[str, Any]] = []
        done: Optional[Finished] = None
        try:
            async for piece in pieces:
                if isinstance(piece, Finished):
                    done = piece
                    break
                text.append(piece.text)
                reasoning.append(piece.reasoning)
                tool_calls.extend(piece.tool_calls)
        except JobFailed as exc:
            raise _public_error(exc) from exc
        finally:
            await pieces.aclose()  # type: ignore[attr-defined]
        if done is None:
            raise CustomLLMError(status_code=502, message="job_lost: The job ended without a result.")
        message = model_response.choices[0].message  # type: ignore[union-attr]
        message.content = "".join(text)
        if any(reasoning):
            message.reasoning_content = "".join(reasoning)
        if tool_calls:
            message.tool_calls = [  # type: ignore[assignment]
                ChatCompletionMessageToolCall(**{k: v for k, v in call.items() if k != "index"}) for call in tool_calls
            ]
        model_response.choices[0].finish_reason = done.finish_reason  # type: ignore[union-attr]
        model_response.model = model
        setattr(model_response, "usage", Usage(**_usage_block(done, await _weighted(ticket, email, done, user_id))))
        return model_response

    def completion(self, *args: Any, **kwargs: Any) -> Any:
        raise CustomLLMError(status_code=500, message="The Pleiades provider only runs asynchronously.")

    def streaming(self, *args: Any, **kwargs: Any) -> Any:
        raise CustomLLMError(status_code=500, message="The Pleiades provider only runs asynchronously.")


pleiades_provider = PleiadesProvider()

