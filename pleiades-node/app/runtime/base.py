from dataclasses import dataclass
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
