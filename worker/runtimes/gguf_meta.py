"""A small reader for the GGUF header. It reads the model shape, never the tensors. Pure: only a file or bytes in.

GGUF layout (little endian): magic ``GGUF``, version u32, tensor count u64, key/value count u64, then the key/value
pairs. A key is a string (u64 length, bytes). A value has a type (u32) and its data. Large arrays (the tokenizer
vocabulary) are skipped without reading their elements when the element size is fixed, and string by string
otherwise. Only the keys the memory plan needs are kept.
"""
from __future__ import annotations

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
)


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

    def kv_bytes_per_token(self, bytes_per_element: int = 2) -> int:
        """KV cache bytes for one token of one slot: keys and values of every layer, in f16 by default."""
        return self.n_layers * self.n_head_kv * (self.key_length + self.value_length) * bytes_per_element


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
    architecture = ""
    for _ in range(entries):
        key = _string(handle, MAX_KEY_BYTES).decode("utf-8", "replace")
        kind = _u32(handle)
        wanted = key.endswith(_WANTED_SUFFIXES)
        if kind == _ARRAY:
            items = _array(handle, wanted)
            if wanted and items:
                values[key] = max(items)  # a per-layer list (for example the KV heads): the largest bounds the cache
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
    return GgufInfo(architecture, layers, embd, heads, kv_heads, context, key_len, value_len)


def read_gguf_file(path: str) -> GgufInfo:
    with open(path, "rb") as handle:
        return read_gguf_info(handle)
