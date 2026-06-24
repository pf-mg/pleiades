from .runtime.base import GenParams, LocalRuntime


class NodeExecutor:
    def __init__(self, runtime: LocalRuntime, locally_shared_models: list[str], server_allowed_models: list[str] | None = None):
        self.runtime = runtime
        self.locally_shared_models = set(locally_shared_models)
        self.server_allowed_models = set(server_allowed_models or [])

    def execute(self, model: str, messages: list[dict], timeout_seconds: int = 120) -> dict:
        if model not in self.locally_shared_models:
            return {"ok": False, "error_type": "model_not_authorized", "message": "Modelo não autorizado neste nodo."}
        if self.server_allowed_models and model not in self.server_allowed_models:
            return {"ok": False, "error_type": "model_not_authorized", "message": "Modelo não permitido pelo servidor PLEIADES."}
        result = self.runtime.generate(model, messages, GenParams(timeout_seconds=timeout_seconds))
        return {"ok": True, "response": result.text, "raw_response": result.raw or {}}
