"""The load plan of a hybrid model (full attention every Nth layer, recurrent state in the others).

The fixture is a minimal GGUF with the planning keys of the Loyal 6GB header (qwen35, read once from the published
file) and a sparse body of the published size, so no model data is committed.
"""
import struct

from hypothesis import given, settings, strategies as st

from cli.vram_planner import planned_bytes, vram_budget
from runtimes.gguf_meta import read_gguf_file
from runtimes.llamacpp_plan import build_load_plan, model_figures

MIB = 1024 * 1024
LOYAL_FILE_BYTES = 6_163_839_520
SAFETY_RESERVE = int(0.5 * 1024**3)  # default free_vram_safety_gb
CARD_12GB = 12_227 * MIB
CARD_16GB = 16_303 * MIB


def _string(text: str) -> bytes:
    raw = text.encode()
    return struct.pack("<Q", len(raw)) + raw


def write_loyal_like(path, size=LOYAL_FILE_BYTES):
    def u32(key, value):
        return _string(key) + struct.pack("<II", 4, value)

    items = [
        _string("general.architecture") + struct.pack("<I", 8) + _string("qwen35"),
        u32("qwen35.block_count", 65), u32("qwen35.context_length", 262144), u32("qwen35.embedding_length", 5120),
        u32("qwen35.attention.head_count", 24), u32("qwen35.attention.head_count_kv", 4),
        u32("qwen35.attention.key_length", 256), u32("qwen35.attention.value_length", 256),
        u32("qwen35.nextn_predict_layers", 1), u32("qwen35.full_attention_interval", 4),
        u32("qwen35.ssm.conv_kernel", 4), u32("qwen35.ssm.state_size", 128), u32("qwen35.ssm.group_count", 16),
        u32("qwen35.ssm.time_step_rank", 48), u32("qwen35.ssm.inner_size", 6144),
        _string("tokenizer.ggml.tokens") + struct.pack("<IIQ", 9, 8, 2) + _string("a") + _string("bb"),
    ]
    header = b"GGUF" + struct.pack("<IQQ", 3, 0, len(items)) + b"".join(items)
    with open(path, "wb") as handle:
        handle.write(header)
        handle.truncate(size)
    return str(path)


def _plan(model, total, **kwargs):
    return build_load_plan(model, budget_bytes=vram_budget(total, SAFETY_RESERVE), slots=1, ceiling=262144, **kwargs)


def test_the_header_counts_only_the_layers_with_a_kv_cache(tmp_path):
    info = read_gguf_file(write_loyal_like(tmp_path / "loyal.gguf", size=1 << 20))
    assert info.n_kv_layers == 17  # 16 full-attention layers of the 64 main ones plus the prediction layer
    assert info.kv_bytes_per_token() == 17 * 4 * (256 + 256) * 2
    assert info.kv_bytes_per_token(34 / 32, 34 / 32) < info.kv_bytes_per_token() / 1.8
    # 48 recurrent layers: convolution (3 * (6144 + 2 * 16 * 128)) plus state (128 * 6144), in f32
    assert info.recurrent_state_bytes() == 48 * (3 * 10240 + 128 * 6144) * 4


def test_loyal_fits_12gb_and_16gb_cards_with_headroom(tmp_path):
    model = write_loyal_like(tmp_path / "loyal.gguf")
    small, large = _plan(model, CARD_12GB), _plan(model, CARD_16GB)
    assert small.plan.context >= 32768 and small.plan.parallel == 1
    assert large.plan.context > small.plan.context
    for card, planned in ((CARD_12GB, small), (CARD_16GB, large)):
        needed = planned_bytes(planned.figures.weights, planned.figures.kv_per_token, planned.plan.context, 1, planned.figures.overhead)
        assert needed <= card - SAFETY_RESERVE


def test_a_quantized_kv_cache_grows_the_context(tmp_path):
    model = write_loyal_like(tmp_path / "loyal.gguf")
    f16 = _plan(model, CARD_12GB)
    q8 = _plan(model, CARD_12GB, cache_type_k="q8_0", cache_type_v="q8_0")
    assert q8.plan.context > f16.plan.context


def test_a_dense_model_keeps_a_cache_in_every_layer(tmp_path):
    from tests.worker.test_model_fetch import write_gguf  # noqa: PLC0415 - the plain Llama-style fixture

    info = read_gguf_file(str(write_gguf(tmp_path / "dense.gguf")))
    assert info.n_kv_layers == info.n_layers == 32 and info.recurrent_state_bytes() == 0
    assert info.kv_bytes_per_token() == 32 * 8 * (128 + 128) * 2


@settings(max_examples=40, deadline=None)
@given(
    small=st.integers(1, 200_000), extra=st.integers(0, 200_000),
    slots=st.integers(1, 8), more_slots=st.integers(0, 8),
    k=st.sampled_from(["f16", "q8_0", "q4_0"]),
)
def test_planned_bytes_are_monotone_in_context_and_slots_for_a_hybrid_model(tmp_path_factory, small, extra, slots, more_slots, k):
    """**Validates: Requirements 5.1, 5.2, 5.7**"""
    model = write_loyal_like(tmp_path_factory.getbasetemp() / "hybrid.gguf", size=1 << 20)
    lower, _ = model_figures(model, slots=slots, cache_type_k=k, cache_type_v=k)
    higher, _ = model_figures(model, slots=slots + more_slots, cache_type_k=k, cache_type_v=k)
    base = planned_bytes(lower.weights, lower.kv_per_token, small, slots, lower.overhead)
    assert planned_bytes(lower.weights, lower.kv_per_token, small + extra, slots, lower.overhead) >= base
    assert planned_bytes(higher.weights, higher.kv_per_token, small, slots + more_slots, higher.overhead) >= base
