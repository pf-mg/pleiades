"""Property 23: Reasoning counts as output.

Feature: distributed-inference-workers, Property 23: Reasoning counts as output

**Validates: Requirements 16.4**
"""

from __future__ import annotations

import asyncio
from zoneinfo import ZoneInfo

from hypothesis import given, settings, strategies as st

from server.quotas.ledger import MemoryUsageStore, UsageLedger
from server.quotas.meter import UsageMeter
from server.quotas.reservations import output_estimate_from_bytes

USER_ID = "11111111-1111-4111-8111-111111111111"

byte_counts = st.integers(min_value=0, max_value=10_000_000)
multipliers = st.floats(min_value=0.1, max_value=10.0, allow_nan=False, allow_infinity=False)


async def _close(multiplier: float, input_tokens: int, text_bytes: int, reasoning_bytes: int, output_tokens: int = 0):
    store = MemoryUsageStore()
    meter = UsageMeter(
        UsageLedger(store, ZoneInfo("UTC")),
        multiplier_of=lambda model: _const(multiplier),
        owner_of=lambda worker_id: _const(None),
    )
    ticket = await meter.open("model-x", "model-x")
    weighted = await meter.close(
        ticket,
        f"{USER_ID}@example.test",
        "worker-1",
        input_tokens,
        output_tokens,
        user_id=USER_ID,
        text_bytes=text_bytes,
        reasoning_bytes=reasoning_bytes,
    )
    return weighted, store.records


async def _const(value):
    return value


@settings(max_examples=100, deadline=None)
@given(text_bytes=byte_counts, reasoning_bytes=byte_counts, extra=byte_counts)
def test_output_estimate_does_not_decrease_with_reasoning(text_bytes, reasoning_bytes, extra):
    base = output_estimate_from_bytes(text_bytes, reasoning_bytes)
    assert output_estimate_from_bytes(text_bytes, reasoning_bytes + extra) >= base
    assert output_estimate_from_bytes(text_bytes, reasoning_bytes) >= output_estimate_from_bytes(text_bytes)
    assert base == -(-(text_bytes + reasoning_bytes) // 3)


@settings(max_examples=100, deadline=None)
@given(
    input_tokens=st.integers(min_value=0, max_value=100_000),
    text_bytes=byte_counts,
    reasoning_bytes=byte_counts,
    multiplier=multipliers,
)
def test_weighted_tokens_include_reasoning_tokens(input_tokens, text_bytes, reasoning_bytes, multiplier):
    without, _ = asyncio.run(_close(multiplier, input_tokens, text_bytes, 0))
    with_reasoning, records = asyncio.run(_close(multiplier, input_tokens, text_bytes, reasoning_bytes))
    assert with_reasoning >= without
    expected_output = output_estimate_from_bytes(text_bytes, reasoning_bytes)
    assert with_reasoning == (input_tokens + expected_output) * multiplier
    assert records[0].output_tokens == expected_output


@settings(max_examples=50, deadline=None)
@given(
    reported=st.integers(min_value=1, max_value=100_000),
    text_bytes=byte_counts,
    reasoning_bytes=byte_counts,
)
def test_reported_output_tokens_are_not_recounted(reported, text_bytes, reasoning_bytes):
    _, records = asyncio.run(_close(1.0, 10, text_bytes, reasoning_bytes, output_tokens=reported))
    assert records[0].output_tokens == reported
