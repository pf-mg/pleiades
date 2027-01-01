"""Public_Model_Id round trip and spelling-independent derivation.
Feature: distributed-inference-workers, Property 12: Public_Model_Id round trip
**Validates: Requirements 8.1, 8.2**
"""
from __future__ import annotations
from hypothesis import given, settings, strategies as st
from server.governance.model_id import _NOISE, PublicModelId, derive, format, parse
_family = st.one_of(
    st.sampled_from(["qwen3", "llama3.1", "gemma2", "phi4", "mistral", "deepseek-r1", "granite3.3"]),
    st.from_regex(r"[a-z][a-z]{1,10}(-[a-z]{2,6})?", fullmatch=True).filter(
        lambda f: not f.startswith(("meta", "google")) and f not in ("mistralai",) and not _NOISE.intersection(f.split("-"))
    ),
)
_number = st.one_of(
    st.integers(1, 999).map(str),
    st.tuples(st.integers(1, 9), st.integers(1, 9)).map(lambda t: f"{t[0]}.{t[1]}"),
)
_size = st.one_of(
    st.tuples(_number, st.sampled_from("mbt")).map("".join),
    st.tuples(st.integers(2, 16), st.integers(1, 99), st.sampled_from("mbt")).map(lambda t: f"{t[0]}x{t[1]}{t[2]}"),
)
_quant = st.one_of(
    st.sampled_from(["bf16", "f16", "f32", "q4_k_m", "q8_0", "q5_k_s", "iq4_xs", "q2_k"]),
    st.tuples(st.integers(1, 8), st.lists(st.sampled_from(["k", "m", "s", "0", "1", "xs"]), max_size=2)).map(
        lambda t: "q" + "_".join([str(t[0]), *t[1]])
    ),
)
_ids = st.builds(PublicModelId, _family, _size, _quant)
def _case(text: str, flips: list) -> str:
    return "".join(c.upper() if flips[i % len(flips)] else c for i, c in enumerate(text))
_flips = st.lists(st.booleans(), min_size=1, max_size=5)
@settings(max_examples=300)
@given(_ids)
def test_parse_format_round_trip(model_id):
    assert parse(format(model_id)) == model_id
    assert parse(str(model_id)) == model_id
@settings(max_examples=300)
@given(_ids)
def test_derive_from_own_parts_is_unchanged(model_id):
    parts = {"family": model_id.family, "size": model_id.size, "quantization": model_id.quantization}
    assert derive(parts) == model_id
    assert derive(format(model_id)) == model_id
@settings(max_examples=300)
@given(_ids, _flips, _flips, _flips, st.booleans())
def test_spelling_variants_derive_the_same_identifier(model_id, f1, f2, f3, padded):
    base = derive({"family": model_id.family, "size": model_id.size, "quantization": model_id.quantization})
    pad = " " if padded else ""
    variant = derive(
        {
            "family": pad + _case(model_id.family, f1) + pad,
            "size": pad + _case(model_id.size, f2) + pad,
            "quantization": pad + _case(model_id.quantization, f3).replace("_", "-") + pad,
        }
    )
    assert variant == base == model_id


@settings(max_examples=200)
@given(_ids)
def test_derive_from_file_name_matches_parts(model_id):
    if model_id.family.endswith(tuple("0123456789")) and "-" in model_id.family:
        return
    name = f"{model_id.family}-{model_id.size}-{model_id.quantization}.gguf"
    assert derive(name) == model_id


def test_examples():
    assert derive({"family": "Qwen-3", "size": "8.0B", "quantization": "Q4_K_M"}) == PublicModelId("qwen3", "8b", "q4_k_m")
    assert derive("Qwen3-8B-Q4_K_M.gguf") == derive("qwen3:8b-q4_k_m") == PublicModelId("qwen3", "8b", "q4_k_m")
    assert derive({"family": "qwen3", "size": "8b"}) is None
    assert parse("qwen3:8b") is None and parse(None) is None
