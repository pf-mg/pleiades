from dataclasses import dataclass, field
from collections.abc import AsyncIterator
from typing import Any, Protocol, runtime_checkable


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

# -- Runtime_Adapter contract (the Runtime_Manager calls runtimes only through it) --
RUNTIME_KIND_MANAGED = "managed"
RUNTIME_KIND_DETECTED = "detected"
STATUS_AVAILABLE = "available"
STATUS_UNAVAILABLE = "unavailable"


@dataclass(frozen=True)
class RuntimeInfo:
    """What ``discover`` learns about a reachable runtime. ``kind`` is derived from the adapter's ``managed`` flag."""
    name: str
    version: str = ""
    managed: bool = False
    backend: str = ""  # e.g. "cuda"; empty when the runtime does not say
    status: str = STATUS_AVAILABLE
    builds: tuple = ()  # llama.cpp builds installed side by side: ``{variant, version, commit}``

    @property
    def kind(self) -> str:
        return RUNTIME_KIND_MANAGED if self.managed else RUNTIME_KIND_DETECTED

    def to_hello(self) -> dict[str, object]:
        """Wire shape of one ``hello.runtimes`` entry."""
        hello: dict[str, object] = {"name": self.name, "version": self.version, "managed": self.managed, "kind": self.kind, "backend": self.backend, "status": self.status}
        if self.builds:
            hello["builds"] = [dict(b) for b in self.builds]
        return hello


@dataclass(frozen=True)
class ModelMemory:
    """Where a loaded model sits, in bytes. ``offloaded_bytes > 0`` makes the Worker unload it."""
    vram_bytes: int = 0
    offloaded_bytes: int = 0


@dataclass(frozen=True)
class ModelEntry:
    """One model in a runtime catalog: installed, loaded, context and memory."""
    name: str
    installed: bool = True
    loaded: bool = False
    context: int | None = None
    size_bytes: int = 0
    memory: ModelMemory | None = None


@dataclass
class Chunk:
    """One streamed piece. Answer text and reasoning travel separately."""
    content: str = ""
    reasoning: str = ""
    finish_reason: str | None = None
    usage: dict | None = None
    tool_calls: list = field(default_factory=list)  # OpenAI-format tool calls, as in ``StreamEvent``


@runtime_checkable
class RuntimeAdapter(Protocol):
    name: str  # "llamacpp" | "ollama" | "vllm"
    managed: bool

    async def discover(self) -> RuntimeInfo | None: ...
    async def catalog(self) -> list[ModelEntry]: ...
    async def load(self, model: str, plan: Any) -> Any: ...
    async def unload(self, model: str) -> None: ...
    async def memory(self) -> dict[str, ModelMemory]: ...
    def stream_chat(self, request: Any) -> AsyncIterator[Chunk]: ...
    def capabilities(self) -> frozenset[str]: ...