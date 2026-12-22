"""Property 4: usage totals are keyed by user_id, independent of key, client, or label.

For any sequence of usage events for several users (each with an arbitrary App_Key, client and e-mail label),
interleaved with key-rotation and e-mail-change events, `window_totals(user_id, now)` equals the sum, in a reference
model, of the weighted tokens of that `user_id` inside each window. Key and label events change nothing.

**Validates: Requirements 2.1, 2.3, 2.4, 3.1**
"""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest
from hypothesis import given, settings, strategies as st

from server.quotas.ledger import CLIENTS, MemoryUsageStore, UsageLedger, UsageRecord

ZONE = ZoneInfo("America/Sao_Paulo")
NOW = datetime(2025, 3, 12, 15, 30, tzinfo=timezone.utc)
_user_ids = st.sampled_from(
    [
        "11111111-1111-4111-8111-111111111111",
        "22222222-2222-4222-8222-222222222222",
        "33333333-3333-4333-8333-333333333333",
    ]
)
# Labels are deliberately shared across users and vary per event: the e-mail must never select rows.
_labels = st.sampled_from(["ana@example", "Ana@Example", "bob@example", "new-address@example"])


def _usage():
    return st.builds(
        lambda user_id, label, client, inp, out, weight, age, partial: UsageRecord(
            user_id,
            label,
            "m",
            "m",
            inp,
            out,
            weight,
            NOW - timedelta(seconds=age),
            client=client,
            partial=partial,
        ),
        _user_ids,
        _labels,
        st.sampled_from(sorted(CLIENTS)),
        st.integers(0, 5000),
        st.integers(0, 5000),
        st.sampled_from([0.0, 1.0, 0.5, 2.0, 3.5]),
        st.integers(0, 70 * 24 * 3600),
        st.booleans(),
    )


# A key rotation or an e-mail change carries no usage; it is part of the sequence to show it has no effect.
_events = st.one_of(_usage(), st.tuples(st.sampled_from(["rotate-key", "change-email"]), _user_ids, _labels))


def _reference(rows: list[UsageRecord], user_id: str) -> dict[str, float]:
    local = NOW.astimezone(ZONE)
    midnight = local.replace(hour=0, minute=0, second=0, microsecond=0)
    starts = {
        "5h": NOW - timedelta(hours=5),
        "week": midnight - timedelta(days=midnight.weekday()),
        "month": midnight.replace(day=1),
    }
    mine = [r for r in rows if r.user_id == user_id]
    return {
        name: sum((r.input_tokens + r.output_tokens) * r.weight for r in mine if start <= r.at <= NOW)
        for name, start in starts.items()
    }


@settings(max_examples=100, deadline=None)
@given(events=st.lists(_events, max_size=30), user_id=_user_ids)
def test_window_totals_are_keyed_by_user_id(events, user_id: str) -> None:
    rows = [event for event in events if isinstance(event, UsageRecord)]

    async def scenario() -> dict[str, float]:
        ledger = UsageLedger(MemoryUsageStore(), ZONE)
        for event in events:
            if isinstance(event, UsageRecord):
                await ledger.record(event)
        return await ledger.window_totals(user_id, NOW)

    totals = asyncio.run(scenario())
    expected = _reference(rows, user_id)
    assert set(totals) == {"5h", "week", "month"}
    for name in expected:
        assert totals[name] == pytest.approx(expected[name])
