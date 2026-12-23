import json

import httpx

from .base import OUT_OF_MEMORY, GenParams, GenResult, RuntimeHealth, RuntimeStreamError, StreamEvent, is_out_of_memory
from cli.security import validate_runtime_security


GPU_LAYERS = 999
_CONTEXT_MARKERS = ("context length", "context window", "context size")


def _is_context_exceeded(body: str) -> bool:
    lowered = body.lower()
    return any(marker in lowered for marker in _CONTEXT_MARKERS)


def _arguments(value) -> dict:
    """OpenAI sends tool-call arguments as a JSON string; Ollama wants an object."""
    if isinstance(value, dict):
        return value
    try:
        parsed = json.loads(value) if isinstance(value, str) and value else {}
    except ValueError:
        return {}
    return parsed if isinstance(parsed, dict) else {}


def to_ollama_messages(messages: list[dict]) -> list[dict]:
    """OpenAI-style messages to ``/api/chat`` messages: tool-call arguments become objects, tool results carry ``tool_name``."""
    names: dict[str, str] = {}
    out = []
    for message in messages:
        message = dict(message)
        calls = message.get("tool_calls")
        if isinstance(calls, list) and calls:
            converted = []
            for call in calls:
                function = dict((call or {}).get("function") or {})
                function["arguments"] = _arguments(function.get("arguments"))
                if isinstance(call, dict) and call.get("id") and function.get("name"):
                    names[str(call["id"])] = str(function["name"])
                converted.append({"function": function})
            message["tool_calls"] = converted
        if message.get("role") == "tool":
            name = message.pop("name", None) or names.get(str(message.get("tool_call_id")))
            message.pop("tool_call_id", None)
            if name:
                message["tool_name"] = name
        out.append(message)
    return out


class OllamaRuntime:
    name = "ollama"

    def __init__(self, base_url: str = "http://127.0.0.1:11434", timeout: int = 120):
        self.base_url = base_url.rstrip("/")
        self.timeout = timeout
        self.model_sizes: dict[str, int] = {}  # model name -> size on disk in bytes, from the last list_models()
        self.cloud_models: frozenset[str] = frozenset()  # models served by a remote host (remote_host / remote_model), from the last list_models()

    def health_check(self) -> RuntimeHealth:
        report = validate_runtime_security("ollama", self.base_url, timeout=5)
        return RuntimeHealth(ok=report["safe_to_use"], detail="ok" if report["safe_to_use"] else ",".join(report["warnings"]))

    def list_models(self) -> list[str]:
        with httpx.Client(timeout=5, trust_env=False) as client:
            res = client.get(f"{self.base_url}/api/tags")
            res.raise_for_status()
        models = res.json().get("models", [])
        self.model_sizes = {m["name"]: int(m.get("size") or 0) for m in models}
        self.cloud_models = frozenset(m["name"] for m in models if m.get("remote_host") or m.get("remote_model"))
        return [m["name"] for m in models]

    def loaded(self) -> list[dict]:
        """Models in memory now, from ``/api/ps``: ``{"name", "size", "size_vram"}`` in bytes. Raises when Ollama fails."""
        with httpx.Client(timeout=5, trust_env=False) as client:
            res = client.get(f"{self.base_url}/api/ps")
            res.raise_for_status()
        return [
            {"name": m["name"], "size": int(m.get("size") or 0), "size_vram": int(m.get("size_vram") or 0)}
            for m in res.json().get("models", [])
        ]

    def ps(self) -> list[dict]:
        """Like ``loaded`` with ``expires_at`` (text) added. The Owner-use tracker reads it to see a refreshed keep-alive."""
        with httpx.Client(timeout=5, trust_env=False) as client:
            res = client.get(f"{self.base_url}/api/ps")
            res.raise_for_status()
        return [
            {
                "name": m["name"],
                "size": int(m.get("size") or 0),
                "size_vram": int(m.get("size_vram") or 0),
                "expires_at": str(m.get("expires_at") or ""),
            }
            for m in res.json().get("models", [])
        ]

    def load(self, model: str) -> None:
        """Load ``model`` with a request that has no prompt. It sends no ``keep_alive``, so ``OLLAMA_KEEP_ALIVE`` decides how long it stays."""
        with httpx.Client(timeout=self.timeout * 5, trust_env=False) as client:
            res = client.post(f"{self.base_url}/api/generate", json={"model": model})
            res.raise_for_status()

    def unload(self, model: str) -> None:
        """Free the memory of ``model`` right away (``keep_alive`` 0). Raises when Ollama fails."""
        with httpx.Client(timeout=30, trust_env=False) as client:
            res = client.post(f"{self.base_url}/api/generate", json={"model": model, "keep_alive": 0})
            res.raise_for_status()

    def generate(self, model: str, messages: list[dict[str, str]], params: GenParams) -> GenResult:
        with httpx.Client(timeout=params.timeout_seconds or self.timeout, trust_env=False) as client:
            res = client.post(
                f"{self.base_url}/api/chat",
                json={"model": model, "messages": messages, "stream": False, "options": {"num_gpu": GPU_LAYERS}},
            )
            res.raise_for_status()
        data = res.json()
        return GenResult(text=data.get("message", {}).get("content", data.get("response", "")), raw=data)

    async def astream_chat(self, model: str, messages: list[dict], params: dict, timeout: float = 600, prefix: str = ""):
        """Yield ``StreamEvent`` from ``/api/chat``. Cancelling the task closes the connection.

        ``prefix`` is the answer an interrupted job already produced. Ollama continues a conversation that ends with an
        assistant message, so the prefix is sent as that last message.
        """
        if prefix:
            messages = [*messages, {"role": "assistant", "content": prefix}]
        options = {k: params[k] for k in ("temperature", "top_p", "seed", "stop", "presence_penalty", "frequency_penalty") if params.get(k) is not None}
        if params.get("max_tokens") is not None:
            options["num_predict"] = params["max_tokens"]
        options["num_gpu"] = GPU_LAYERS  # every layer on the GPU, never the CPU
        body = {"model": model, "messages": to_ollama_messages(messages), "stream": True, "options": options}
        if params.get("tools"):
            body["tools"] = params["tools"]
        tool_count = 0
        try:
            async with httpx.AsyncClient(timeout=httpx.Timeout(timeout, connect=5), trust_env=False) as client:
                async with client.stream("POST", f"{self.base_url}/api/chat", json=body) as res:
                    if res.status_code >= 400:
                        if is_out_of_memory((await res.aread()).decode("utf-8", "replace")):
                            raise RuntimeStreamError(OUT_OF_MEMORY, False)
                        raise RuntimeStreamError(f"runtime_http_{res.status_code}", res.status_code >= 500)
                    async for line in res.aiter_lines():
                        if not line.strip():
                            continue
                        try:
                            data = json.loads(line)
                        except ValueError:
                            raise RuntimeStreamError("runtime_invalid_response") from None
                        if data.get("error"):
                            if is_out_of_memory(str(data["error"])):
                                raise RuntimeStreamError(OUT_OF_MEMORY, False)
                            if _is_context_exceeded(str(data["error"])):
                                raise RuntimeStreamError("runtime_context_exceeded", False)
                            raise RuntimeStreamError("runtime_error")
                        message = data.get("message") or {}
                        event = StreamEvent(delta=message.get("content") or "", reasoning_delta=message.get("thinking") or "")
                        for call in message.get("tool_calls") or []:
                            function = (call or {}).get("function") or {}
                            event.tool_calls.append(
                                {
                                    "index": tool_count,
                                    "id": f"call_{tool_count}",
                                    "type": "function",
                                    "function": {"name": str(function.get("name") or ""), "arguments": json.dumps(function.get("arguments") or {})},
                                }
                            )
                            tool_count += 1
                        if data.get("done"):
                            event.finish_reason = "tool_calls" if tool_count else ("length" if data.get("done_reason") == "length" else "stop")
                            event.usage = {
                                "prompt_tokens": int(data.get("prompt_eval_count") or 0),
                                "completion_tokens": int(data.get("eval_count") or 0),
                            }
                        yield event
        except httpx.TimeoutException:
            raise RuntimeStreamError("runtime_timeout") from None
        except httpx.HTTPError:
            raise RuntimeStreamError("runtime_unavailable") from None
