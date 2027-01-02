"""A small reader for the GGUF header. It reads the model shape, never the tensors. Pure: only a file or bytes in.

GGUF layout (little endian): magic ``GGUF``, version u32, tensor count u64, key/value count u64, then the key/value
pairs. A key is a string (u64 length, bytes). A value has a type (u32) and its data. Large arrays (the tokenizer
vocabulary) are skipped without reading their elements when the element size is fixed, and string by string
otherwise. Only the keys the memory plan needs are kept.
"""
from __future__ import annotations

import math
import struct
from dataclasses import dataclass
from typing import BinaryIO, Optional

MAGIC = b"GGUF"
MAX_KEY_BYTES = 1024
MAX_STRING_BYTES = 64 * 1024 * 1024
MAX_ENTRIES = 1_000_000

_FIXED = {0: 1, 1: 1, 2: 2, 3: 2, 4: 4, 5: 4, 6: 4, 7: 1, 10: 8, 11: 8, 12: 8}
_INT_FORMAT = {0: "<B", 1: "<b", 2: "<H", 3: "<h", 4: "<I", 5: "<i", 10: "<Q", 11: "<q"}
_STRING, _ARRAY = 8, 9
_WANTED_SUFFIXES = (
    ".block_count", ".embedding_length", ".context_length", ".attention.head_count",
    ".attention.head_count_kv", ".attention.key_length", ".attention.value_length",
    ".full_attention_interval", ".nextn_predict_layers", ".ssm.conv_kernel", ".ssm.state_size", ".ssm.group_count",
    ".ssm.time_step_rank", ".ssm.inner_size",
)

# Bytes per element of the KV cache types ``--cache-type-k`` and ``--cache-type-v`` accept (ggml block sizes).
CACHE_ELEMENT_BYTES = {"f16": 2.0, "q8_0": 34 / 32, "q4_0": 18 / 32}
# Recurrent layers of an architecture that publishes no ``<arch>.ssm.*`` keys: a conservative state per layer.
FALLBACK_STATE_ELEMENTS_PER_EMBD = 1024
STATE_ELEMENT_BYTES = 4  # the recurrent state is kept in f32


class GgufError(Exception):
    """The file is not a GGUF file this reader understands."""


@dataclass(frozen=True)
class GgufInfo:
    """The figures of the model shape. ``n_head_kv`` and the head sizes fall back to the values of plain attention."""

    architecture: str
    n_layers: int
    n_embd: int
    n_head: int
    n_head_kv: int
    context_length: int
    key_length: int
    value_length: int
    kv_heads_by_layer: tuple[int, ...] = ()  # the per-layer list of KV heads when the header has one (0: no cache)
    full_attention_interval: int = 0  # hybrid models: every Nth layer is full attention, the others are recurrent
    nextn_layers: int = 0  # multi-token-prediction layers at the end of the stack
    ssm_conv_kernel: int = 0
    ssm_state_size: int = 0
    ssm_group_count: int = 0
    ssm_inner_size: int = 0

    def kv_layer_heads(self) -> tuple[int, ...]:
        """KV heads of each layer that has a KV cache.

        A per-layer list in the header wins (a 0 means no cache). Otherwise every layer has one, except in a hybrid model
        (``full_attention_interval`` N > 1) where only every Nth layer of the main stack does. The multi-token-prediction
        layers are counted as attention layers, which may overestimate and never underestimates.
        """
        if self.kv_heads_by_layer:
            return tuple(h for h in self.kv_heads_by_layer if h > 0)
        if self.full_attention_interval > 1:
            main = max(0, self.n_layers - self.nextn_layers)
            full = sum(1 for i in range(main) if (i + 1) % self.full_attention_interval == 0)
            return (self.n_head_kv,) * (full + min(self.nextn_layers, self.n_layers))
        return (self.n_head_kv,) * self.n_layers

    @property
    def n_kv_layers(self) -> int:
        return len(self.kv_layer_heads())

    def kv_bytes_per_token(self, bytes_per_element: float = 2, bytes_per_value: Optional[float] = None) -> int:
        """KV cache bytes for one token of one slot, rounded up. Only layers with a cache count, and the cache does not
        depend on the recurrent layers. ``bytes_per_element`` is for keys, ``bytes_per_value`` (default: the same) for values."""
        heads = sum(self.kv_layer_heads())
        values = bytes_per_element if bytes_per_value is None else bytes_per_value
        return math.ceil(heads * (self.key_length * bytes_per_element + self.value_length * values))

    def recurrent_state_bytes(self) -> int:
        """Fixed bytes of the recurrent state of one slot (it does not grow with the context).

        With the ``<arch>.ssm.*`` keys: per recurrent layer, the convolution state ``(kernel - 1) * (inner + 2 * groups *
        state)`` plus the state ``state * inner``, in f32. Without them: ``n_embd * 1024`` elements per layer (an
        overestimate for the known architectures, about 6 times the real figure of a 5120-wide qwen35). Dense models: 0.
        """
        layers = self.n_layers - self.n_kv_layers
        if layers <= 0:
            return 0
        if self.ssm_inner_size and self.ssm_state_size:
            conv = max(0, self.ssm_conv_kernel - 1) * (self.ssm_inner_size + 2 * self.ssm_group_count * self.ssm_state_size)
            per_layer = conv + self.ssm_state_size * self.ssm_inner_size
        else:
            per_layer = self.n_embd * FALLBACK_STATE_ELEMENTS_PER_EMBD
        return layers * per_layer * STATE_ELEMENT_BYTES


def _take(handle: BinaryIO, size: int) -> bytes:
    data = handle.read(size)
    if len(data) != size:
        raise GgufError("truncated")
    return data


def _u32(handle: BinaryIO) -> int:
    return struct.unpack("<I", _take(handle, 4))[0]


def _u64(handle: BinaryIO) -> int:
    return struct.unpack("<Q", _take(handle, 8))[0]


def _string(handle: BinaryIO, limit: int) -> bytes:
    length = _u64(handle)
    if length > limit:
        raise GgufError("string too long")
    return _take(handle, length)


def _skip(handle: BinaryIO, size: int) -> None:
    handle.seek(size, 1)


def _scalar(handle: BinaryIO, kind: int) -> Optional[int]:
    """An integer value, or ``None`` for a type that is not an integer (its bytes are consumed)."""
    fmt = _INT_FORMAT.get(kind)
    if fmt is not None:
        return struct.unpack(fmt, _take(handle, struct.calcsize(fmt)))[0]
    if kind in _FIXED:
        _skip(handle, _FIXED[kind])
        return None
    if kind == _STRING:
        _string(handle, MAX_STRING_BYTES)
        return None
    raise GgufError("unknown value type")


def _array(handle: BinaryIO, keep: bool) -> list[int]:
    kind, count = _u32(handle), _u64(handle)
    if count > 1 << 40:
        raise GgufError("array too long")
    if kind in _FIXED and not (keep and kind in _INT_FORMAT):
        _skip(handle, _FIXED[kind] * count)
        return []
    if kind == _STRING:
        for _ in range(count):
            _skip(handle, _u64(handle))
        return []
    if kind in _INT_FORMAT:
        return [int(_scalar(handle, kind) or 0) for _ in range(count)]
    raise GgufError("unsupported array type")  # arrays of arrays do not occur in model headers


def read_gguf_info(handle: BinaryIO) -> GgufInfo:
    """Read the model shape from an open binary file or stream. Raises ``GgufError`` when a needed key is missing."""
    if _take(handle, 4) != MAGIC:
        raise GgufError("not a GGUF file")
    version = _u32(handle)
    if version < 2 or version > 3:
        raise GgufError("unsupported GGUF version")
    _u64(handle)  # tensor count
    entries = _u64(handle)
    if entries > MAX_ENTRIES:
        raise GgufError("too many entries")
    values: dict[str, int] = {}
    lists: dict[str, list[int]] = {}
    architecture = ""
    for _ in range(entries):
        key = _string(handle, MAX_KEY_BYTES).decode("utf-8", "replace")
        kind = _u32(handle)
        wanted = key.endswith(_WANTED_SUFFIXES)
        if kind == _ARRAY:
            items = _array(handle, wanted)
            if wanted and items:
                values[key] = max(items)  # a per-layer list (for example the KV heads): the largest bounds the cache
                lists[key] = items
            continue
        if kind == _STRING:
            text = _string(handle, MAX_STRING_BYTES)
            if key == "general.architecture":
                architecture = text.decode("utf-8", "replace")
            continue
        number = _scalar(handle, kind)
        if wanted and number is not None:
            values[key] = number
    if not architecture:
        raise GgufError("no architecture")

    def get(suffix: str) -> Optional[int]:
        return values.get(f"{architecture}.{suffix}")

    layers, embd, context = get("block_count"), get("embedding_length"), get("context_length")
    if not layers or not embd or not context:
        raise GgufError("missing model shape")
    heads = get("attention.head_count") or 1
    kv_heads = get("attention.head_count_kv") or heads
    key_len = get("attention.key_length") or max(1, embd // heads)
    value_len = get("attention.value_length") or key_len
    per_layer = lists.get(f"{architecture}.attention.head_count_kv", [])
    by_layer = tuple(per_layer) if len(per_layer) == layers else ()
    return GgufInfo(
        architecture, layers, embd, heads, kv_heads, context, key_len, value_len, by_layer,
        get("full_attention_interval") or 0, get("nextn_predict_layers") or 0, get("ssm.conv_kernel") or 0,
        get("ssm.state_size") or 0, get("ssm.group_count") or 0, get("ssm.inner_size") or 0,
    )


def read_gguf_file(path: str) -> GgufInfo:
    with open(path, "rb") as handle:
        return read_gguf_info(handle)
