"""Public_Model_Id: the name one model has no matter which Worker serves it (Requirement 8).

The form is ``family:size-quantization`` (for example ``qwen3:8b-q4_k_m``). The module is pure: no I/O.

* ``derive(metadata)`` builds the identifier from a metadata mapping or from a GGUF file name, a Hugging Face
  repository or an Ollama tag. It returns ``None`` when family, size or quantization is missing.
* ``format`` and ``parse`` convert between ``PublicModelId`` and its text. ``parse(format(x)) == x``.
* Deriving again from an identifier's own parts returns the same identifier.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from typing import Any, Mapping, Optional, Union

_FAMILY = r"[a-z][a-z0-9._-]{0,63}"
_SIZE = r"(?:\d+x\d+(?:\.\d+)?|\d+(?:\.\d+)?)[mbt]"
_QUANT = r"(?:i?q\d+(?:_[a-z0-9]+)*|bf16|f16|f32)"
_PUBLIC_ID = re.compile(rf"(?P<family>{_FAMILY}):(?P<size>{_SIZE})-(?P<quantization>{_QUANT})")

_SIZE_TOKEN = re.compile(rf"{_SIZE}", re.IGNORECASE)
_QUANT_TOKEN = re.compile(_QUANT, re.IGNORECASE)
_SPLIT = re.compile(r"[\s/:]+")

# Known family spellings, ``<name>[-_ ]<version>`` becomes ``<name><version>`` ("Qwen-3" and "qwen3" are one family).
_VERSIONED_FAMILIES = ("qwen", "llama", "gemma", "phi", "mistral", "deepseek", "granite", "glm", "smollm", "olmo")
_VERSIONED = re.compile(rf"^(?:meta[- ])?(?P<name>{'|'.join(_VERSIONED_FAMILIES)})[-_ ]+(?P<version>\d[a-z0-9.]*)$")
_FAMILY_ALIASES = {"meta-llama": "llama", "mistralai": "mistral", "google": "gemma"}
# Words that follow the size in a model name but are not part of the family.
_NOISE = frozenset({"instruct", "chat", "base", "it", "gguf", "hf", "thinking", "reasoning"})
_QUANT_ALIASES = {"fp16": "f16", "float16": "f16", "bfloat16": "bf16", "fp32": "f32", "float32": "f32"}


@dataclass(frozen=True)
class PublicModelId:
    family: str
    size: str
    quantization: str

    def __str__(self) -> str:
        return format(self)


def format(model_id: PublicModelId) -> str:  # noqa: A001 - the name is part of the module contract
    """``family:size-quantization``."""
    return f"{model_id.family}:{model_id.size}-{model_id.quantization}"


def parse(text: object) -> Optional[PublicModelId]:
    """The identifier written by ``format``, or ``None`` when ``text`` does not have the form."""
    if not isinstance(text, str):
        return None
    match = _PUBLIC_ID.fullmatch(text)
    if match is None:
        return None
    return PublicModelId(match.group("family"), match.group("size"), match.group("quantization"))


# -- normalization --


def normalize_family(value: object) -> Optional[str]:
    if not isinstance(value, str):
        return None
    text = re.sub(r"[\s_]+", "-", value.strip().lower())
    versioned = _VERSIONED.match(text.replace("-", " "))
    if versioned is not None:
        text = versioned.group("name") + versioned.group("version")
    text = _FAMILY_ALIASES.get(text, text).strip("-.")
    return text if re.fullmatch(_FAMILY, text) else None

def _number(value: float) -> str:
    text = f"{value:.1f}" if value < 10 else f"{value:.0f}"
    return text[:-2] if text.endswith(".0") else text


def normalize_size(value: object) -> Optional[str]:
    """``8B``, ``8.0b``, ``"8 B"`` and ``8030000000`` all become ``8b``; a count of parameters is rounded."""
    if isinstance(value, bool):
        return None
    if isinstance(value, (int, float)):
        if value <= 0 or value != value or value == float("inf"):
            return None
        for unit, scale in (("t", 1e12), ("b", 1e9), ("m", 1e6)):
            if value >= scale:
                return _number(value / scale) + unit
        return None
    if not isinstance(value, str):
        return None
    text = re.sub(r"\s+", "", value.strip().lower())
    if text.isdigit() and len(text) > 6:
        return normalize_size(int(text))
    match = re.fullmatch(r"(?:(\d+)x)?(\d+(?:\.\d+)?)([mbt])", text)
    if match is None:
        return None
    amount = float(match.group(2))
    if amount <= 0:
        return None
    experts = f"{match.group(1)}x" if match.group(1) else ""
    return f"{experts}{_number(amount)}{match.group(3)}"


def normalize_quantization(value: object) -> Optional[str]:
    if not isinstance(value, str):
        return None
    text = value.strip().lower().replace("-", "_")
    text = _QUANT_ALIASES.get(text, text)
    return text if re.fullmatch(_QUANT, text) else None


# -- derivation --


def _from_name(text: str) -> tuple[Optional[str], Optional[str], Optional[str]]:
    """Family, size and quantization read from a file name, repository name or Ollama reference."""
    name = text.strip()
    name = re.sub(r"^(?:https?://)?(?:hf\.co|huggingface\.co)/", "", name, flags=re.IGNORECASE)
    tag = None
    if ":" in name:
        name, _, tag = name.partition(":")
    name = name.rsplit("/", 1)[-1]
    name = re.sub(r"\.gguf$", "", name, flags=re.IGNORECASE)
    tokens = [t for t in re.split(r"-", name) if t]
    if tag:
        tokens += [t for t in tag.split("-") if t]
    size_at = next((i for i, t in enumerate(tokens) if _SIZE_TOKEN.fullmatch(t)), None)
    quant = next((t for t in reversed(tokens) if _QUANT_TOKEN.fullmatch(t)), None)
    if size_at is None:
        return None, None, quant
    family = "-".join(t for t in tokens[:size_at] if t.lower() not in _NOISE)
    return family, tokens[size_at], quant


def derive(metadata: Union[Mapping[str, Any], str, None]) -> Optional[PublicModelId]:
    """The Public_Model_Id of a model, or ``None`` when it cannot be derived (Requirement 8.5).

    ``metadata`` is a name (a GGUF file, a Hugging Face repository such as ``org/Qwen3-8B-GGUF:Q4_K_M`` or an
    Ollama tag) or a mapping. The mapping may hold ``family`` (or ``name``/``architecture``), ``size`` (or
    ``parameter_size``/``parameters``) and ``quantization`` (or ``quantization_level``/``file_type``); a missing
    part is read from ``reference``, ``filename`` or ``repository``. Spelling differences are normalized away.
    """
    family = size = quant = None
    if isinstance(metadata, str):
        name_family, name_size, name_quant = _from_name(metadata)
    elif isinstance(metadata, Mapping):
        for key in ("family", "model_family", "architecture"):
            family = family or normalize_family(metadata.get(key))
        for key in ("size", "parameter_size", "parameters", "parameter_count"):
            size = size or normalize_size(metadata.get(key))
        for key in ("quantization", "quantization_level", "quant", "file_type"):
            quant = quant or normalize_quantization(metadata.get(key))
        name_family = name_size = name_quant = None
        for key in ("reference", "filename", "file_name", "repository", "repo", "name", "model"):
            value = metadata.get(key)
            if isinstance(value, str) and value:
                name_family, name_size, name_quant = _from_name(value)
                break
    else:
        return None
    family = family or normalize_family(name_family)
    size = size or normalize_size(name_size)
    quant = quant or normalize_quantization(name_quant)
    if family is None or size is None or quant is None:
        return None
    return PublicModelId(family, size, quant)
