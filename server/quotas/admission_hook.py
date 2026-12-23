"""Gateway callback that applies the admission decision before a chat request is routed.

It writes the queue priority (and the wait limit of a ``wait_low`` request) in the request metadata, where the
``pleiades`` provider reads them, and answers 429 with ``Retry-After`` when the decision is ``reject``.
Registered in ``litellm_settings.callbacks``. Without an active ``AdmissionService`` the request goes ahead.
"""

from __future__ import annotations

import logging
from typing import Any, Mapping, Optional

from fastapi import HTTPException
from litellm.integrations.custom_logger import CustomLogger
from litellm.proxy._types import ProxyException
from litellm.proxy.common_utils.openai_error_payload import relayed_provider_specific_fields

from server.errors import PLEIADES_CODE_FIELD

from server.quotas.admission import (
    PRIORITY_KEY,
    REJECT,
    RESERVATION_KEY,
    RETRY_AFTER_KEY,
    WAIT_KEY,
    WAIT_LOW,
    active_admission,
)
from server.quotas.reservations import TOO_MANY_REQUESTS, canonical_user_id, request_token_estimate

logger = logging.getLogger(__name__)

WAIT_TIMEOUT_CODE = "quota_wait_timeout"
_CHAT_CALLS = frozenset({"completion", "acompletion", "text_completion", "atext_completion"})


def carried_code(exc: Exception) -> Optional[str]:
    """Pleiades code the provider error carries as data, read the way the gateway relays it to the client."""
    fields = relayed_provider_specific_fields(exc)
    code = fields.get(PLEIADES_CODE_FIELD) if isinstance(fields, Mapping) else None
    return code if isinstance(code, str) else None


def _subject_of(user_api_key_dict: Any) -> str:
    """The User_Id of the caller (canonical lowercase UUID), or ``""`` when the token has none.

    Only the ``user_id`` field counts. The e-mail is a label and is never a quota key. A token without a User_Id
    (an Admin session on the admin listener) is not a quota subject.
    """
    value = getattr(user_api_key_dict, "user_id", None)
    if not isinstance(value, str):
        return ""
    try:
        return canonical_user_id(value)
    except ValueError:
        return ""


class AdmissionHook(CustomLogger):
    async def async_pre_call_hook(  # type: ignore[override]
        self, user_api_key_dict: Any, cache: Any, data: dict[str, Any], call_type: str
    ) -> dict[str, Any]:
        service = active_admission()
        model = data.get("model")
        user_id = _subject_of(user_api_key_dict)
        if service is None or call_type not in _CHAT_CALLS or not isinstance(model, str) or not user_id:
            return data
        try:
            admission = await service.decide(user_id, model, token_estimate=request_token_estimate(data))
        except Exception:  # noqa: BLE001 - without a reservation the request is not admitted (Req 5.15)
            logger.exception("admission could not be decided")
            raise ProxyException(
                message="The quota service is unavailable.",
                type="server_error",
                param=None,
                code=503,
                openai_code="service_unavailable",
            ) from None
        if admission.kind == TOO_MANY_REQUESTS:
            raise ProxyException(
                message="Too many requests are in flight for this account.",
                type="rate_limit_error",
                param=None,
                code=429,
                headers={"Retry-After": str(admission.retry_after)},
                openai_code=TOO_MANY_REQUESTS,
            )
        if admission.kind == REJECT:
            raise ProxyException(
                message="The usage quota is exhausted.",
                type="rate_limit_error",
                param=None,
                code=429,
                headers={"Retry-After": str(admission.retry_after)},
                openai_code="quota_exceeded",
            )
        metadata = data.get("metadata")
        if not isinstance(metadata, dict):
            metadata = {}
            data["metadata"] = metadata
        metadata[PRIORITY_KEY] = admission.priority
        if admission.reservation_id is not None:
            metadata[RESERVATION_KEY] = admission.reservation_id
        if admission.kind == WAIT_LOW:
            metadata[WAIT_KEY] = admission.wait_seconds
            metadata[RETRY_AFTER_KEY] = admission.retry_after
        return data

    async def async_post_call_failure_hook(  # type: ignore[override]
        self, request_data: dict[str, Any], original_exception: Exception, user_api_key_dict: Any, *args: Any, **kwargs: Any
    ) -> Optional[HTTPException]:
        """The gateway drops the headers of a provider error, so ``Retry-After`` of an ended wait is put back here."""
        metadata = request_data.get("metadata")
        retry_after = metadata.get(RETRY_AFTER_KEY) if isinstance(metadata, dict) else None
        if retry_after is None or carried_code(original_exception) != WAIT_TIMEOUT_CODE:
            return None
        return HTTPException(
            status_code=429,
            detail={"message": "No worker became free for a request over the quota.", PLEIADES_CODE_FIELD: WAIT_TIMEOUT_CODE},
            headers={"Retry-After": str(retry_after)},
        )


admission_hook = AdmissionHook()
