"""Global error handler: every error body has the format of its route.

Chat routes answer in the OpenAI format (``error`` is an object with ``message``,
``type`` and ``code``). Every other route answers in the flat format the Rocket
clients read (``error`` is the code, plus ``message`` and ``details``).

``ERROR_TABLE`` maps each code to its HTTP status and OpenAI ``type``. Internal
errors never carry internal details in the body, and validation errors never
echo the submitted values, because those can hold prompts.

This module does not import the gateway at module level, so it can be tested alone.
"""

from __future__ import annotations

import logging
from typing import Any, Mapping, Optional

from fastapi.exceptions import RequestValidationError
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.requests import Request
from starlette.responses import JSONResponse, Response

from server.observability.metrics import record_error

logger = logging.getLogger(__name__)

CHAT_PATHS: frozenset[str] = frozenset({"/v1/chat/completions", "/chat/completions"})

INVALID_REQUEST = "invalid_request_error"
AUTHENTICATION = "authentication_error"
PERMISSION = "permission_error"
NOT_FOUND = "not_found_error"
RATE_LIMIT = "rate_limit_error"
SERVER = "server_error"

# code -> (HTTP status, OpenAI type)
ERROR_TABLE: dict[str, tuple[int, str]] = {
    "invalid_token": (401, AUTHENTICATION),
    "account_pending": (403, PERMISSION),
    "identity_unavailable": (503, SERVER),
    "forbidden_origin": (403, PERMISSION),
    "not_found": (404, NOT_FOUND),
    "forbidden": (403, PERMISSION),
    "missing_model": (400, INVALID_REQUEST),
    "model_not_available": (404, NOT_FOUND),
    "quota_exceeded": (429, RATE_LIMIT),
    "quota_wait_timeout": (429, RATE_LIMIT),
    "too_many_requests": (429, RATE_LIMIT),
    "max_retries_exceeded": (502, SERVER),
    "job_timed_out": (504, SERVER),
    "worker_lost": (502, SERVER),
    "own_worker_unavailable": (503, SERVER),
    "internal_error": (500, SERVER),
    "conflict": (409, INVALID_REQUEST),
    "confirmation_required": (409, INVALID_REQUEST),
    "vram_required": (400, INVALID_REQUEST),
    # Codes of the admin routes of worker-model-push-and-panel (the list is ``server.admin.error_codes``).
    "invalid_model_reference": (400, INVALID_REQUEST),
    "override_required": (409, INVALID_REQUEST),
    "worker_offline": (409, INVALID_REQUEST),
    "worker_revoked": (409, INVALID_REQUEST),
    "runtime_not_supported": (409, INVALID_REQUEST),
    "agent_too_old": (409, INVALID_REQUEST),
    "runtime_not_safe": (409, INVALID_REQUEST),
    "push_in_progress": (409, INVALID_REQUEST),
    "insufficient_disk": (409, INVALID_REQUEST),
    "disk_unknown": (409, INVALID_REQUEST),
    "cloud_model": (409, INVALID_REQUEST),
    "model_not_allowed": (409, INVALID_REQUEST),
    "model_not_found": (404, NOT_FOUND),
    "registry_unreachable": (503, SERVER),
    "invalid_revision": (400, INVALID_REQUEST),
    "hf_file_ambiguous": (409, INVALID_REQUEST),
    "hf_hash_unavailable": (409, INVALID_REQUEST),
    "model_allocated": (409, INVALID_REQUEST),
    "model_busy": (409, INVALID_REQUEST),
    "model_source_not_allowed": (409, INVALID_REQUEST),
    "worker_not_found": (404, NOT_FOUND),
    "operation_not_found": (404, NOT_FOUND),
    "invalid_pause_duration": (400, INVALID_REQUEST),
    "pause_duration_required": (400, INVALID_REQUEST),
    "already_paused": (409, INVALID_REQUEST),
    "pause_set_by_admin": (409, INVALID_REQUEST),
    "own_worker_paused": (503, SERVER),
    "worker_paused": (503, SERVER),
    # Generic codes for errors raised by the gateway or by FastAPI itself.
    "invalid_request": (400, INVALID_REQUEST),
    "unauthorized": (401, AUTHENTICATION),
    "method_not_allowed": (405, INVALID_REQUEST),
    "payload_too_large": (413, INVALID_REQUEST),
    "rate_limited": (429, RATE_LIMIT),
    "bad_gateway": (502, SERVER),
    "service_unavailable": (503, SERVER),
    "gateway_timeout": (504, SERVER),
}

# Generic code for an HTTP status that has no specific Pleiades code.
_STATUS_TO_CODE: dict[int, str] = {
    400: "invalid_request",
    401: "unauthorized",
    403: "forbidden",
    404: "not_found",
    405: "method_not_allowed",
    409: "conflict",
    413: "payload_too_large",
    429: "rate_limited",
    502: "bad_gateway",
    503: "service_unavailable",
    504: "gateway_timeout",
}

# The provider error carries this code as data (``openai_code`` of the proxy exception), never read from the text.
PROVIDER_CODE_OWN_WORKER = "own_worker_unavailable"
# Field of ``provider_specific_fields`` in which the provider error carries its code through the gateway.
PLEIADES_CODE_FIELD = "pleiades_code"
# Fixed client text of the codes the provider carries, so the gateway's exception prefix never reaches the client.
PROVIDER_MESSAGES: dict[str, str] = {
    "worker_lost": "The worker was lost before the job finished.",
    "max_retries_exceeded": "The job failed after all retries.",
    "job_timed_out": "The job did not finish in time.",
    "quota_wait_timeout": "No worker became free for a request over the quota.",
    PROVIDER_CODE_OWN_WORKER: "Your own worker is not available.",
    "own_worker_paused": "The worker of the owner is paused.",
}
INTERNAL_MESSAGE = "Internal server error."
MISSING_MODEL_MESSAGE = "The 'model' field is required."


def is_chat_path(path: str) -> bool:
    return path in CHAT_PATHS


def code_for_status(status: int) -> str:
    """Generic error code for an HTTP status."""
    if status in _STATUS_TO_CODE:
        return _STATUS_TO_CODE[status]
    if 400 <= status < 500:
        return "invalid_request"
    return "internal_error"


def error_body(code: str, message: str, *, chat: bool, details: Optional[Mapping[str, Any]] = None) -> dict[str, Any]:
    """Body of an error in the format of the route."""
    if chat:
        _, error_type = ERROR_TABLE.get(code, (500, SERVER))
        return {"error": {"message": message, "type": error_type, "code": code}}
    return {"error": code, "message": message, "details": dict(details or {})}


def error_response(
    code: str,
    message: str,
    *,
    chat: bool,
    status: Optional[int] = None,
    details: Optional[Mapping[str, Any]] = None,
    headers: Optional[Mapping[str, str]] = None,
) -> JSONResponse:
    """JSON response for ``code``. ``status`` overrides the table only for codes the table does not know."""
    table_status = ERROR_TABLE.get(code, (status or 500, SERVER))[0]
    record_error(code)
    return JSONResponse(
        error_body(code, message, chat=chat, details=details),
        status_code=table_status,
        headers=dict(headers) if headers else None,
    )


def _split_detail(detail: Any) -> tuple[Optional[str], str, dict[str, Any]]:
    """Return ``(code, message, details)`` from the ``detail`` of an HTTPException."""
    if isinstance(detail, str):
        return None, detail, {}
    if isinstance(detail, dict):
        raw_code = detail.get("code")
        raw_error = detail.get("error")
        code = next((c for c in (raw_code, raw_error) if isinstance(c, str) and c in ERROR_TABLE), None)
        message = next(
            (
                m
                for m in (detail.get("message"), raw_error if code is None else None, raw_code if code is None else None)
                if isinstance(m, str) and m
            ),
            "",
        )
        skip = {"code", "error", "message", "type", "param"}
        return code, message, {k: v for k, v in detail.items() if k not in skip}
    if detail is None:
        return None, "", {}
    return None, str(detail), {}


def _reason(status: int) -> str:
    from http import HTTPStatus  # noqa: PLC0415

    try:
        return HTTPStatus(status).phrase
    except ValueError:
        return "Error"


def _safe_headers(headers: Optional[Mapping[str, str]]) -> Optional[dict[str, str]]:
    """Keep only headers that describe the retry, never the old content headers."""
    if not headers:
        return None
    keep = {k: v for k, v in headers.items() if k.lower() in ("retry-after", "www-authenticate")}
    return keep or None


def response_for_status(
    request: Request,
    status: int,
    detail: Any,
    headers: Optional[Mapping[str, str]] = None,
) -> JSONResponse:
    """Response for an error that carries an HTTP status and a free-form detail."""
    chat = is_chat_path(request.url.path)
    code, message, details = _split_detail(detail)
    generic = code is None
    if code is None:
        code = code_for_status(status)
    if status >= 500 and (generic or code == "internal_error"):
        # Never forward internal text from a server error that has no specific Pleiades code.
        code = "internal_error" if status == 500 or code == "internal_error" else code
        message = INTERNAL_MESSAGE if code == "internal_error" else _reason(status)
        details = {}
    if not message:
        message = _reason(status)
    # A specific Pleiades code fixes the status. A generic code keeps the status it came with.
    out_status = status if generic else ERROR_TABLE[code][0]
    record_error(code)
    return JSONResponse(
        error_body(code, message, chat=chat, details=details),
        status_code=out_status,
        headers=_safe_headers(headers),
    )


async def http_exception_handler(request: Request, exc: StarletteHTTPException) -> Response:
    return response_for_status(request, exc.status_code, exc.detail, exc.headers)


def _public_validation_errors(errors: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Location, message and type only. The submitted ``input`` is dropped."""
    return [
        {
            "loc": [str(part) for part in error.get("loc", ())],
            "msg": str(error.get("msg", "")),
            "type": str(error.get("type", "")),
        }
        for error in errors
    ]


def _model_is_missing(errors: list[dict[str, Any]]) -> bool:
    for error in errors:
        loc = tuple(str(part) for part in error.get("loc", ()))
        if loc and loc[-1] == "model" and error.get("type") == "missing":
            return True
    return False


async def validation_exception_handler(request: Request, exc: RequestValidationError) -> Response:
    chat = is_chat_path(request.url.path)
    errors = _public_validation_errors(list(exc.errors()))
    if chat and _model_is_missing(list(exc.errors())):
        return error_response("missing_model", MISSING_MODEL_MESSAGE, chat=True)
    return error_response(
        "invalid_request",
        "Invalid request.",
        chat=chat,
        details={"errors": errors},
    )


async def proxy_exception_handler(request: Request, exc: Exception) -> Response:
    """Gateway exceptions carry ``message`` and a status in ``code`` (string or int)."""
    try:
        status = int(getattr(exc, "code", None) or getattr(exc, "status_code", 500))
    except (TypeError, ValueError):
        status = 500
    if not 400 <= status <= 599:
        status = 500  # an error response never carries a 1xx, 2xx or 3xx status
    message = str(getattr(exc, "message", "") or "")
    openai_code = getattr(exc, "openai_code", None)
    detail: dict[str, Any] = {"message": message}
    fields = getattr(exc, "provider_specific_fields", None)
    carried = fields.get(PLEIADES_CODE_FIELD) if isinstance(fields, Mapping) else None
    for candidate in (openai_code, carried):
        if isinstance(candidate, str) and candidate in ERROR_TABLE:
            detail["code"] = candidate
            break
    if detail.get("code") in PROVIDER_MESSAGES:
        detail = {"code": detail["code"], "message": PROVIDER_MESSAGES[detail["code"]]}
    if status >= 500 and "code" not in detail:
        detail = {"code": "internal_error"}
    headers = getattr(exc, "headers", None)
    return response_for_status(request, status, detail, headers if isinstance(headers, Mapping) else None)


async def unhandled_exception_handler(request: Request, exc: Exception) -> Response:
    """Any other exception: 500 with no internal detail. The cause goes to the log only."""
    logger.error("unhandled error on %s: %s", request.url.path, type(exc).__name__, exc_info=exc)
    return error_response("internal_error", INTERNAL_MESSAGE, chat=is_chat_path(request.url.path))


def install_error_handlers(app: Any) -> Any:
    """Replace the handlers of the gateway app. Call before the app starts."""
    app.add_exception_handler(StarletteHTTPException, http_exception_handler)
    app.add_exception_handler(RequestValidationError, validation_exception_handler)
    app.add_exception_handler(Exception, unhandled_exception_handler)
    try:
        from litellm.proxy._types import ProxyException  # noqa: PLC0415
    except Exception:  # noqa: BLE001 - the gateway is optional for tests of this module
        logger.debug("gateway ProxyException not importable; handler not installed")
    else:
        app.add_exception_handler(ProxyException, proxy_exception_handler)
    return app
