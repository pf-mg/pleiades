"""Reasoning normalization keeps order and separates reasoning from content.

Feature: distributed-inference-workers, Property 22: Reasoning normalization
**Validates: Requirements 16.1, 16.2, 16.3**
"""
from __future__ import annotations

from hypothesis import given, settings, strategies as st

from server.provider.reasoning import REASONING_FIELDS, normalize_delta, normalized_delta_dict

_text = st.text(max_size=12)


@st.composite
def _delta(draw):
    """A source delta with content and at most one reasoning field."""
    d: dict[str, str] = {}
    if draw(st.booleans()):
        d["content"] = draw(_text)
    field = draw(st.sampled_from((None, *REASONING_FIELDS)))
    if field:
        d[field] = draw(_text)
    return d


@settings(max_examples=100)
@given(st.lists(_delta(), max_size=20))
def test_reasoning_normalization(deltas):
    out = [normalized_delta_dict(d) for d in deltas]

    # 16.1: reasoning from any field lands under reasoning_content, in order.
    src_reasoning = [
        d[f] for d in deltas for f in REASONING_FIELDS if f in d
    ]
    assert [o["reasoning_content"] for o in out if "reasoning_content" in o] == [
        r for r in src_reasoning if r
    ]
    for o in out:
        assert set(o) <= {"content", "reasoning_content"}

    # 16.3: content is the concatenation of the source content, with no
    # reasoning text mixed in.
    assert "".join(o.get("content", "") for o in out) == "".join(
        d.get("content", "") for d in deltas
    )
    for d, o in zip(deltas, out):
        content, reasoning = normalize_delta(d)
        assert content == d.get("content", "")
        assert o.get("content", "") == content
        assert o.get("reasoning_content", "") == reasoning


@settings(max_examples=100)
@given(st.lists(_delta(), max_size=20))
def test_order_is_preserved_per_delta(deltas):
    # 16.2: each delta maps to one output delta at the same position, so
    # reasoning arriving before content stays before it.
    out = [normalized_delta_dict(d) for d in deltas]
    assert len(out) == len(deltas)
    for d, o in zip(deltas, out):
        has_text = any(d.get(k) for k in ("content", *REASONING_FIELDS))
        assert bool(o) == has_text
