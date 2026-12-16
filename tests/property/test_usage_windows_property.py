"""The count per window equals the reference sum.

For any sequence of usages (e-mail, key, client, tokens, weight and time), `window_totals(email, now)` equals the
sum, in a reference model, of the weighted tokens of that e-mail inside each window, whatever the key and client.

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
_emails = st.sampled_from(["a-USER", "b-USER", "A-USER"])


def _usage():
    return st.builds(
        lambda email, client, key, inp, out, weight, age: (
            UsageRecord(
                email, "m", "m", inp, out, weight, NOW - timedelta(seconds=age), client=client
            ),
            key,
        ),
        _emails,
        st.sampled_from(sorted(CLIENTS)),
        st.sampled_from(["k1", "k2", "k3"]),  # the key does not take part in the sum
        st.integers(0, 5000),
        st.integers(0, 5000),
        st.sampled_from([0.0, 1.0, 0.5, 2.0, 3.5]),
        st.integers(0, 70 * 24 * 3600),
    )


def _reference(rows: list[UsageRecord], email: str) -> dict[str, float]:
    local = NOW.astimezone(ZONE)
    midnight = local.replace(hour=0, minute=0, second=0, microsecond=0)
    starts = {
        "5h": NOW - timedelta(hours=5),
        "week": midnight - timedelta(days=midnight.weekday()),
        "month": midnight.replace(day=1),
    }
    mine = [r for r in rows if r.email.lower() == email.lower()]
    return {
        name: sum((r.input_tokens + r.output_tokens) * r.weight for r in mine if start <= r.at <= NOW)
        for name, start in starts.items()
    }


@settings(max_examples=100, deadline=None)
@given(usages=st.lists(_usage(), max_size=25), email=_emails)
def test_window_totals_equal_the_reference_sum(usages, email: str) -> None:
    rows = [record for record, _key in usages]

    async def scenario() -> dict[str, float]:
        ledger = UsageLedger(MemoryUsageStore(), ZONE)
        for record in rows:
            await ledger.record(record)
        return await ledger.window_totals(email, NOW)

    totals = asyncio.run(scenario())
    expected = _reference(rows, email)
    assert set(totals) == {"5h", "week", "month"}
    for name in expected:
        assert totals[name] == pytest.approx(expected[name])
