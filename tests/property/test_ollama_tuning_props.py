"""Properties of the pure Ollama tuning decisions (spec worker-ollama-runtime-tuning)."""

from __future__ import annotations

import tempfile
from pathlib import Path

from hypothesis import given, settings, strategies as st

from worker.cli import ollama_tuning as ot

MINOR_MAJOR = st.integers(min_value=0, max_value=200)
PARSABLE = st.tuples(MINOR_MAJOR, MINOR_MAJOR).map(lambda p: f"{p[0]}.{p[1]}")
CAPABILITY_TEXTS = st.one_of(
    PARSABLE,
    st.sampled_from(["", "x", "12", "12.", ".5", "1.2.3", "a.b", "-1.0", "9.0", "12.0", "100.1"]),
    st.text(max_size=8),
)
VARIABLE_NAMES = st.sampled_from(ot.TUNING_VARIABLES)
EXISTING = st.dictionaries(st.sampled_from(ot.TUNING_VARIABLES + ("OTHER",)), st.text(max_size=6), max_size=5)


# Feature: worker-ollama-runtime-tuning, Property 1: Compute capability ordering and backend answer
@settings(max_examples=100, deadline=None)
@given(
    st.tuples(MINOR_MAJOR, MINOR_MAJOR),
    st.tuples(MINOR_MAJOR, MINOR_MAJOR),
    st.lists(CAPABILITY_TEXTS, max_size=5),
    st.booleans(),
    st.integers(min_value=0, max_value=5),
)
def test_capability_order_and_backend_answer(a, b, others, v12_exists, position):
    # **Validates: Requirements 1.1, 1.2, 1.3, 1.4**
    parsed_a = ot.parse_compute_capability(f"{a[0]}.{a[1]}")
    parsed_b = ot.parse_compute_capability(f"{b[0]}.{b[1]}")
    assert parsed_a == a and parsed_b == b
    assert (parsed_a < parsed_b) == (a < b)  # integer parts, never decimal: 9.0 < 12.0

    rule_min = ot.BACKEND_RULE.min_compute_capability
    texts = list(others)
    texts.insert(min(position, len(texts)), f"{a[0]}.{a[1]}")
    answer = ot.prefer_cuda_v12(texts, v12_exists)
    parsable = [p for p in map(ot.parse_compute_capability, texts) if p is not None]
    assert answer == (v12_exists and any(p >= rule_min for p in parsable))
    if not v12_exists or not parsable:
        assert answer is False

    # Raising one capability never turns yes into no.
    if answer:
        raised = [f"{a[0] + 1}.{a[1]}" if t == f"{a[0]}.{a[1]}" else t for t in texts]
        assert ot.prefer_cuda_v12(raised, v12_exists) is True


# Feature: worker-ollama-runtime-tuning, Property 2: Variable_Plan content
@settings(max_examples=100, deadline=None)
@given(st.booleans(), EXISTING, st.integers(min_value=0, max_value=4))
def test_variable_plan_content(prefer_v12, existing, gpus):
    # **Validates: Requirements 1.5, 1.6, 1.7, 1.8, 1.9, 8.1**
    plan = ot.build_variable_plan(prefer_v12, existing, gpus)
    assert plan == ot.build_variable_plan(prefer_v12, dict(existing), gpus)
    assert not set(plan.write) & set(plan.kept)
    for name, value in plan.kept.items():
        assert existing.get(name) == value and value != ""
    for name in plan.write:
        assert not existing.get(name)

    def has_value(name):
        return bool(existing.get(name))

    expected = {}
    if gpus >= 1:
        expected[ot.VAR_MAX_LOADED] = "1"
        expected[ot.VAR_KEEP_ALIVE] = "-1"
    if prefer_v12:
        expected[ot.VAR_LLM_LIBRARY] = "cuda_v12"
        expected[ot.VAR_CACHE_MAXSIZE] = "4294967296"
    assert plan.write == {k: v for k, v in expected.items() if not has_value(k)}
    assert set(plan.kept) == {k for k in expected if has_value(k)}
    assert plan.write.get(ot.VAR_MAX_LOADED, "1") == "1"  # no rule for another value


RECORDS = st.builds(
    ot.TuningRecord,
    st.dictionaries(st.text(min_size=1, max_size=12), st.text(max_size=12), max_size=6),
    st.one_of(st.none(), st.text(min_size=1, max_size=30)),
)


# Feature: worker-ollama-runtime-tuning, Property 3: Tuning_Record round trip
@settings(max_examples=100, deadline=None)
@given(RECORDS)
def test_tuning_record_round_trip(record):
    # **Validates: Requirements 3.1, 3.2, 3.3, 3.9**
    with tempfile.TemporaryDirectory() as folder:
        path = Path(folder) / ot.TUNING_FILE
        ot.write_record(path, record)
        read = ot.read_record(path)
        assert read == record
        first = path.read_text(encoding="utf-8")
        ot.write_record(path, read)
        assert ot.read_record(path) == record
        assert path.read_text(encoding="utf-8") == first


# Feature: worker-ollama-runtime-tuning, Property 4: First-chunk decision is monotonic
@settings(max_examples=100, deadline=None)
@given(
    st.floats(min_value=0, max_value=1000, allow_nan=False),
    st.floats(min_value=0, max_value=1000, allow_nan=False),
)
def test_first_chunk_verdict_monotonic(x, y):
    # **Validates: Requirements 4.12**
    a, b = sorted((x, y))
    if ot.first_chunk_verdict(a) == "above":
        assert ot.first_chunk_verdict(b) == "above"
    for t in (a, b):
        assert (ot.first_chunk_verdict(t) == "within") == (t <= ot.FIRST_CHUNK_LIMIT_SECONDS)
