import httpx
from .base import GenParams, GenResult, RuntimeHealth
from ..ollama_security import validate_ollama_security


class OllamaRuntime:
    name = "ollama"

    def __init__(self, base_url: str = "http://127.0.0.1:11434", timeout: int = 120):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout

    def health_check(self) -> RuntimeHealth:
        report = validate_ollama_security(self.base_url, timeout=5)
        return RuntimeHealth(ok=report["safe_to_use"], detail="ok" if report["safe_to_use"] else ",".join(report["warnings"]))

    def list_models(self) -> list[str]:
        with httpx.Client(timeout=10, trust_env=False) as client:
            res = client.get(f"{self.base_url}/api/tags")
            res.raise_for_status()
        return [m["name"] for m in res.json().get("models", [])]

    def generate(self, model: str, messages: list[dict[str, str]], params: GenParams) -> GenResult:
        with httpx.Client(timeout=params.timeout_seconds or self.timeout, trust_env=False) as client:
            res = client.post(f"{self.base_url}/api/chat", json={"model": model, "messages": messages, "stream": False})
            res.raise_for_status()
        data = res.json()
        return GenResult(text=data.get("message", {}).get("content", data.get("response", "")), raw=data)
