"""Which runtime serves a model when more than one can (decision: llama.cpp is the default runtime)."""

from __future__ import annotations

from typing import Iterable, Optional

# First match wins: llama.cpp, then Ollama, then vLLM.
RUNTIME_PREFERENCE: tuple[str, ...] = ("llamacpp", "ollama", "vllm")


def choose_runtime(can_serve: Iterable[str], named: Optional[str] = None) -> Optional[str]:
    """The runtime to use among ``can_serve``.

    An allocation that names a runtime gets that runtime, or ``None`` when it cannot serve. Without a name the
    first runtime of ``RUNTIME_PREFERENCE`` that can serve wins; an unknown runtime name is never chosen.
    """
    available = set(can_serve)
    if named:
        return named if named in available else None
    return next((name for name in RUNTIME_PREFERENCE if name in available), None)
