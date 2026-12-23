"""Gateway callback that resolves the Auto model before the request is routed.

The request for ``auto`` is rewritten to the model the choice picked, so the router sends it to a worker that serves
that model. The original name stays in the metadata for the usage weight (Auto weighs 1) and the routed model goes
back to the client in ``x-pleiades-routed-model``. Registered in ``litellm_settings.callbacks`` after the admission
hook, which still sees ``auto``. Without an active ``AutoRouter`` the request goes ahead untouched. The logic is in
``server.provider.auto_router``, which does not import the gateway.
"""

from __future__ import annotations

from typing import Any, Optional

from litellm.constants import RETURN_RAW_MODEL_NAME_METADATA_KEY
from litellm.integrations.custom_logger import CustomLogger
from litellm.proxy._types import ProxyException

from server.provider.auto_router import AUTO_MODEL, AutoUnavailable, active_auto, rewrite_request, routed_headers

_CHAT_CALLS = frozenset({"completion", "acompletion"})


def _email_of(user_api_key_dict: Any) -> str:
    """The caller's User_Id. The name is kept from before: ``rewrite_request`` still calls its argument ``email``.

    Only ``user_id`` is read, never the e-mail label, so the Auto decision is keyed by the account.
    """
    value = getattr(user_api_key_dict, "user_id", None)
    return value if isinstance(value, str) else ""


class AutoHook(CustomLogger):
    async def async_pre_call_hook(  # type: ignore[override]
        self, user_api_key_dict: Any, cache: Any, data: dict[str, Any], call_type: str
    ) -> dict[str, Any]:
        router = active_auto()
        if router is None or call_type not in _CHAT_CALLS or data.get("model") != AUTO_MODEL:
            return data
        try:
            rewritten = await rewrite_request(router, _email_of(user_api_key_dict), data)
            rewritten["metadata"][RETURN_RAW_MODEL_NAME_METADATA_KEY] = True
            return rewritten
        except AutoUnavailable as error:
            raise ProxyException(
                message=error.message, type="server_error", param=None, code=error.status, openai_code=error.code
            ) from None

    async def async_post_call_response_headers_hook(  # type: ignore[override]
        self,
        data: dict[str, Any],
        user_api_key_dict: Any,
        response: Any,
        request_headers: Optional[dict[str, str]] = None,
        litellm_call_info: Optional[dict[str, Any]] = None,
    ) -> Optional[dict[str, str]]:
        return routed_headers(data)


auto_hook = AutoHook()
