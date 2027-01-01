"""Classification for the Auto model: complexity tier and required capabilities of one request.

The scoring rules (keyword lists, dimension weights, tier boundaries) come from the complexity
router of the gateway (MIT, ``gateway/litellm/router_strategy/complexity_router``), ported here so
the server can classify without importing the gateway. Everything runs locally and calls no model.
Only the text of the newest user message is read, and nothing of it is stored or logged.

"""

from __future__ import annotations

import asyncio
import os
import re
from dataclasses import dataclass
from typing import Any, Callable, Mapping, Optional, Sequence

MIN_TIER = 1
MAX_TIER = 4
DEFAULT_CLASSIFY_MS = 300
DEFAULT_TIER = 2
MAX_SCANNED_CHARS = 20_000

CODE_KEYWORDS = (
    "function", "class", "def", "const", "let", "var", "import", "export", "return", "async", "await", "try",
    "catch", "exception", "error", "debug", "api", "endpoint", "request", "response", "database", "sql", "query",
    "schema", "algorithm", "implement", "refactor", "optimize", "python", "javascript", "typescript", "java",
    "rust", "golang", "react", "vue", "angular", "node", "docker", "kubernetes", "git", "commit", "merge",
    "branch", "pull request",
)  # fmt: skip
REASONING_KEYWORDS = (
    "step by step", "think through", "let's think", "reason through", "analyze this", "break down",
    "explain your reasoning", "show your work", "chain of thought", "think carefully", "consider all", "evaluate",
    "pros and cons", "compare and contrast", "weigh the options", "logical", "deduce", "infer", "conclude",
)  # fmt: skip
TECHNICAL_KEYWORDS = (
    "architecture", "distributed", "scalable", "microservice", "machine learning", "neural network",
    "deep learning", "encryption", "authentication", "authorization", "performance", "latency", "throughput",
    "benchmark", "concurrency", "parallel", "threading", "memory", "cpu", "gpu", "optimization", "protocol", "tcp",
    "http", "grpc", "websocket", "container", "orchestration",
)  # fmt: skip
SIMPLE_KEYWORDS = (
    "what is", "what's", "define", "definition of", "who is", "who was", "when did", "when was", "where is",
    "where was", "how many", "how much", "yes or no", "true or false", "simple", "brief", "short", "quick",
    "hello", "hi", "hey", "thanks", "thank you", "goodbye", "bye", "okay",
)  # fmt: skip

WEIGHTS = {
    "tokens": 0.10,
    "code": 0.30,
    "reasoning": 0.25,
    "technical": 0.25,
    "simple": 0.05,
    "multi_step": 0.03,
    "questions": 0.02,
}
SIMPLE_MEDIUM = 0.15
MEDIUM_COMPLEX = 0.35
COMPLEX_REASONING = 0.60
SHORT_PROMPT_TOKENS = 15
LONG_PROMPT_TOKENS = 400

_CJK = re.compile(r"[\u3040-\u30ff\u3400-\u4dbf\u4e00-\u9fff\uac00-\ud7af]")
_MULTI_STEP = tuple(
    re.compile(pattern, re.IGNORECASE) for pattern in (r"first.*?then", r"step\s*\d", r"\d+\.\s", r"[a-z]\)\s")
)


def _matches(text: str, keyword: str) -> bool:
    if " " in keyword or _CJK.search(keyword):
        return keyword in text
    return re.search(rf"\b{re.escape(keyword)}\b", text) is not None


def _keyword_score(text: str, keywords: Sequence[str], thresholds: tuple[int, int], scores: tuple[float, float]):
    count = sum(1 for keyword in keywords if _matches(text, keyword))
    low, high = thresholds
    if count < low:
        return 0.0, count
    return (scores[1] if count >= high else scores[0]), count


def score_text(text: str) -> tuple[int, float]:
    """Return the tier (1 to 4) and the raw weighted score of a user message."""
    text = text[:MAX_SCANNED_CHARS]
    lowered = text.lower()
    tokens = len(text) // 4
    token_score = -1.0 if tokens < SHORT_PROMPT_TOKENS else 1.0 if tokens > LONG_PROMPT_TOKENS else 0.0
    code, _ = _keyword_score(lowered, CODE_KEYWORDS, (1, 2), (0.5, 1.0))
    reasoning, reasoning_count = _keyword_score(lowered, REASONING_KEYWORDS, (1, 2), (0.7, 1.0))
    technical, _ = _keyword_score(lowered, TECHNICAL_KEYWORDS, (2, 4), (0.5, 1.0))
    simple, _ = _keyword_score(lowered, SIMPLE_KEYWORDS, (1, 2), (-1.0, -1.0))
    multi_step = 0.5 if any(pattern.search(lowered) for pattern in _MULTI_STEP) else 0.0
    questions = 0.5 if text.count("?") > 3 else 0.0
    score = (
        token_score * WEIGHTS["tokens"]
        + code * WEIGHTS["code"]
        + reasoning * WEIGHTS["reasoning"]
        + technical * WEIGHTS["technical"]
        + simple * WEIGHTS["simple"]
        + multi_step * WEIGHTS["multi_step"]
        + questions * WEIGHTS["questions"]
    )
    if reasoning_count >= 2 and score >= SIMPLE_MEDIUM:
        return MAX_TIER, score
    if score < SIMPLE_MEDIUM:
        return 1, score
    if score < MEDIUM_COMPLEX:
        return 2, score
    if score < COMPLEX_REASONING:
        return 3, score
    return MAX_TIER, score


# --- request reading ---------------------------------------------------------------------


@dataclass(frozen=True)
class Needs:
    """Capabilities the request requires from the chosen model."""

    vision: bool = False
    tools: bool = False
    # Set only when the request asks for OCR. ``needs_of`` never sets it: an OCR request names its model.
    ocr: bool = False

    def capabilities(self) -> tuple[str, ...]:
        flags = (("vision", self.vision), ("tools", self.tools), ("ocr", self.ocr))
        return tuple(name for name, required in flags if required)


def _content_parts(content: Any) -> Sequence[Mapping[str, Any]]:
    if not isinstance(content, list):
        return ()
    return [part for part in content if isinstance(part, Mapping)]


def _text_of(content: Any) -> str:
    if isinstance(content, str):
        return content
    return "\n".join(str(part.get("text", "")) for part in _content_parts(content) if part.get("type") == "text")


def last_user_text(messages: Sequence[Any]) -> str:
    """Text of the newest user message, or an empty string."""
    for message in reversed(messages):
        if isinstance(message, Mapping) and message.get("role") == "user":
            return _text_of(message.get("content"))
    return ""


def needs_of(messages: Sequence[Any], params: Optional[Mapping[str, Any]] = None) -> Needs:
    """Read the capabilities a request needs: images require ``vision``, ``tools`` in the body require ``tools``."""
    vision = any(
        part.get("type") in ("image_url", "input_image")
        for message in messages
        if isinstance(message, Mapping)
        for part in _content_parts(message.get("content"))
    )
    return Needs(vision=vision, tools=bool((params or {}).get("tools")))


# --- settings and entry point ------------------------------------------------------------


@dataclass(frozen=True)
class AutoSettings:
    classify_ms: int = DEFAULT_CLASSIFY_MS
    default_tier: int = DEFAULT_TIER
    # Name of a model-based classifier. Empty (the default) keeps the keyword classifier. See `select_scorer`.
    model_classifier: str = ""

    def __post_init__(self) -> None:
        if self.classify_ms <= 0:
            raise ValueError("PLEIADES_AUTO_CLASSIFY_MS must be positive")
        if not MIN_TIER <= self.default_tier <= MAX_TIER:
            raise ValueError(f"PLEIADES_AUTO_DEFAULT_TIER must be between {MIN_TIER} and {MAX_TIER}")

    @classmethod
    def from_env(cls, env: Optional[Mapping[str, str]] = None) -> "AutoSettings":
        env = os.environ if env is None else env

        def read(name: str, default: int) -> int:
            raw = (env.get(name) or "").strip()
            if not raw:
                return default
            try:
                return int(raw)
            except ValueError as exc:
                raise ValueError(f"{name} must be an integer") from exc

        return cls(
            classify_ms=read("PLEIADES_AUTO_CLASSIFY_MS", DEFAULT_CLASSIFY_MS),
            default_tier=read("PLEIADES_AUTO_DEFAULT_TIER", DEFAULT_TIER),
            model_classifier=(env.get("PLEIADES_AUTO_MODEL_CLASSIFIER") or "").strip(),
        )


@dataclass(frozen=True)
class Classification:
    tier: int
    needs: Needs
    timed_out: bool = False


async def classify(
    messages: Sequence[Any],
    params: Optional[Mapping[str, Any]] = None,
    settings: AutoSettings = AutoSettings(),
    scorer: Callable[[str], tuple[int, float]] = score_text,
) -> Classification:
    """Classify a request. After ``settings.classify_ms`` the default tier is used."""
    needs = needs_of(messages, params)
    text = last_user_text(messages)
    try:
        tier, _ = await asyncio.wait_for(asyncio.to_thread(scorer, text), settings.classify_ms / 1000)
    except asyncio.TimeoutError:
        return Classification(settings.default_tier, needs, timed_out=True)
    return Classification(tier, needs)

def report_shows_advantage(agreement: Optional[Mapping[str, Any]]) -> bool:
    """True only when the Auto_Evaluation_Report agreement figures hold a model-based figure above the keyword one."""
    if not isinstance(agreement, Mapping) or not agreement.get("labels"):
        return False
    model, keyword = agreement.get("model_classifier"), agreement.get("classifier")
    numbers = (int, float)
    return isinstance(model, numbers) and isinstance(keyword, numbers) and model > keyword


def select_scorer(
    settings: AutoSettings,
    agreement: Optional[Mapping[str, Any]] = None,
    model_scorer: Optional[Callable[[str], tuple[int, float]]] = None,
) -> Callable[[str], tuple[int, float]]:
    """The keyword scorer, unless a model classifier is configured, supplied and the report shows an advantage (18.5)."""
    if settings.model_classifier and model_scorer is not None and report_shows_advantage(agreement):
        return model_scorer
    return score_text
