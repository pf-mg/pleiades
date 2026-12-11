"""Gateway callback that adds ``usage.pleiades.weighted_tokens`` to the final chunk of a stream (Requirement 27.4).

The gateway rebuilds the usage of a stream from the token counts, so a field the provider adds to its last piece is
lost. The provider keeps the weighted tokens by call id (``server.quotas.meter``) and this hook writes them on the
chunk that carries the usage, just before the chunk goes to the client. Registered in ``litellm_settings.callbacks``.
The non-streaming answer carries the field directly. Checked end to end by ``scripts/e2e-fake-worker.py``.
"""

from __future__ import annotations

from typing import Any, AsyncGenerator

from litellm.integrations.custom_logger import CustomLogger

from server.quotas.meter import forget_weighted, peek_weighted


class UsageHook(CustomLogger):
    async def async_post_call_streaming_iterator_hook(  # type: ignore[override]
        self, user_api_key_dict: Any, response: Any, request_data: dict[str, Any]
    ) -> AsyncGenerator[Any, None]:
        call_id = request_data.get("litellm_call_id")
        try:
            async for item in response:
                usage = getattr(item, "usage", None)
                weighted = peek_weighted(call_id)
                if usage is not None and weighted is not None:
                    usage.pleiades = {"weighted_tokens": weighted}
                yield item
        finally:
            forget_weighted(call_id)


usage_hook = UsageHook()
