import logging
from typing import Callable

import httpx

from .runtime.base import GenParams
from .runtime.registry import RuntimeRegistry
from .runtime.vllm import VllmRuntimeError

logger = logging.getLogger(__name__)


class WorkerExecutor:
    """Runs jobs on the runtime that serves the model, resolved by the RuntimeRegistry.

    Check order: local sharing, central policy, runtime resolution (and strict
    safety gate), runtime call. Error messages are fixed strings and never carry
    prompt text, runtime response bodies or API keys.

    ``runtime_blocked`` is an optional callable ``(runtime_name) -> bool`` that
    returns True when strict mode is active and that runtime is not safe to use.
    """

    def __init__(
        self,
        registry: RuntimeRegistry,
        locally_shared_models: list[str],
        server_allowed_models: list[str] | None = None,
        runtime_blocked: Callable[[str], bool] | None = None,
    ):
        self.registry = registry
        self.locally_shared_models = set(locally_shared_models)
        self.server_allowed_models = set(server_allowed_models or [])
        self.runtime_blocked = runtime_blocked

    def execute(self, model: str, messages: list[dict], timeout_seconds: int = 120) -> dict:
        if model not in self.locally_shared_models:
            return {"ok": False, "error_type": "model_not_authorized", "message": "Model not authorized on this worker."}
        if self.server_allowed_models and model not in self.server_allowed_models:
            return {"ok": False, "error_type": "model_not_authorized", "message": "Model not allowed by the PLEIADES server."}
        runtime = self.registry.resolve(model)
        if runtime is None or (self.runtime_blocked is not None and self.runtime_blocked(runtime.name)):
            return {"ok": False, "error_type": "model_not_authorized", "message": "Model is not served by an active runtime on this worker."}
        try:
            result = runtime.generate(model, messages, GenParams(timeout_seconds=timeout_seconds))
        except VllmRuntimeError as exc:
            logger.warning("runtime %s failed: %s", runtime.name, exc.reason or exc.error_type)
            return self._failure(exc.error_type, runtime.name)
        except httpx.TimeoutException:
            logger.warning("runtime %s failed: timeout", runtime.name)
            return self._failure("runtime_timeout", runtime.name)
        except (httpx.HTTPError, OSError):
            logger.warning("runtime %s failed: connection or HTTP error", runtime.name)
            return self._failure("runtime_unavailable", runtime.name)
        return {"ok": True, "response": result.text, "raw_response": result.raw or {}}

    @staticmethod
    def _failure(error_type: str, runtime_name: str) -> dict:
        if error_type == "runtime_timeout":
            message = f"Runtime {runtime_name} did not answer within the timeout."
        else:
            error_type = "runtime_unavailable"
            message = f"Runtime {runtime_name} is unavailable."
        return {"ok": False, "error_type": error_type, "message": message}
