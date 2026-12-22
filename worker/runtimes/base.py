from dataclasses import dataclass, field
from typing import Protocol


@dataclass
class RuntimeHealth:
    ok: bool
    detail: str = ""


@dataclass
class GenParams:
    temperature: float = 0.2
    max_tokens: int | None = None
    timeout_seconds: int = 120


@dataclass
class GenResult:
    text: str
    raw: dict | None = None


Message = dict[str, str]


class LocalRuntime(Protocol):
    name: str

    def health_check(self) -> RuntimeHealth: ...
    def list_models(self) -> list[str]: ...
    def generate(self, model: str, messages: list[Message], params: GenParams) -> GenResult: ...


@dataclass
class StreamEvent:
    """One piece of a streamed answer. ``finish_reason`` and ``usage`` arrive on the last event."""

    delta: str = ""
    reasoning_delta: str = ""
    tool_calls: list = field(default_factory=list)  # OpenAI-format tool calls: "index", "id", "type", "function"
    finish_reason: str | None = None
    usage: dict | None = None  # {"prompt_tokens": int, "completion_tokens": int}


class RuntimeStreamError(Exception):
    """A streamed generation failed. Never carries prompt or answer text."""

    def __init__(self, code: str, retryable: bool = True):
        super().__init__(code)
        self.code = code
        self.retryable = retryable


OUT_OF_MEMORY = "runtime_out_of_memory"
_OOM_MARKERS = ("out of memory", "more system memory", "insufficient memory", "cudamalloc failed")


def is_out_of_memory(body: str) -> bool:
    """Whether a runtime error body says the model does not fit. Only the markers are inspected, never stored."""
    lowered = body.lower()
    return any(marker in lowered for marker in _OOM_MARKERS)


# Request fields the worker forwards to a runtime. Anything else is dropped.
SAMPLING_PARAMS = ("temperature", "top_p", "max_tokens", "seed", "stop", "presence_penalty", "frequency_penalty")
