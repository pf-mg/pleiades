"""Gateway callback that applies the admission decision before a chat request is routed (Requirements 13.3 to 13.5).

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
    RETRY_AFTER_KEY,
    WAIT_KEY,
    WAIT_LOW,
    active_admission,
)

logger = logging.getLogger(__name__)

WAIT_TIMEOUT_CODE = "quota_wait_timeout"
_CHAT_CALLS = frozenset({"completion", "acompletion", "text_completion", "atext_completion"})
_EMAIL_FIELDS = ("user_id", "end_user_id", "user_email")


def carried_code(exc: Exception) -> Optional[str]:
    """Pleiades code the provider error carries as data, read the way the gateway relays it to the client."""
    fields = relayed_provider_specific_fields(exc)
    code = fields.get(PLEIADES_CODE_FIELD) if isinstance(fields, Mapping) else None
    return code if isinstance(code, str) else None


def _email_of(user_api_key_dict: Any) -> str:
    for name in _EMAIL_FIELDS:
        value = getattr(user_api_key_dict, name, None)
        if isinstance(value, str) and value:
            return value
    return ""


class AdmissionHook(CustomLogger):
    async def async_pre_call_hook(  # type: ignore[override]
        self, user_api_key_dict: Any, cache: Any, data: dict[str, Any], call_type: str
    ) -> dict[str, Any]:
        service = active_admission()
        model = data.get("model")
        email = _email_of(user_api_key_dict)
        if service is None or call_type not in _CHAT_CALLS or not isinstance(model, str) or not email:
            return data
        try:
            admission = await service.decide(email, model)
        except Exception:  # noqa: BLE001 - a failing quota lookup must not stop the chat
            logger.exception("admission could not be decided")
            return data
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
