"""``pleiades`` provider registered in ``litellm_settings.custom_provider_map``.

The router only accepts ``pleiades/<model>`` entries (written by ``ModelCatalog.sync``) when
this provider is registered. The job queue and the streaming arrive with the worker tasks
(8.4 and 8.8). Until then a chat request to a Pleiades model fails with a clear error instead
of hanging.
"""

from __future__ import annotations

from typing import Any

from litellm.llms.custom_llm import CustomLLM


class ProviderNotReady(Exception):
    """Raised while the job queue is not connected to the provider."""

    status_code = 503


class PleiadesProvider(CustomLLM):
    def completion(self, *args: Any, **kwargs: Any) -> Any:
        raise ProviderNotReady("The Pleiades job queue is not available yet.")

    async def acompletion(self, *args: Any, **kwargs: Any) -> Any:
        raise ProviderNotReady("The Pleiades job queue is not available yet.")

    def streaming(self, *args: Any, **kwargs: Any) -> Any:
        raise ProviderNotReady("The Pleiades job queue is not available yet.")

    async def astreaming(self, *args: Any, **kwargs: Any) -> Any:
        raise ProviderNotReady("The Pleiades job queue is not available yet.")


pleiades_provider = PleiadesProvider()
