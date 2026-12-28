"""Properties 9 to 13: the pure functions of the Cluster page (``server.admin.overview``).

Spec worker-model-push-and-panel, design Correctness Properties 9 (worker counts), 10 (VRAM card), 11 (error rate),
12 (Alerts) and 13 (chart time bucketing).
"""
from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from hypothesis import given, settings, strategies as st

from server.admin import overview as ov

NOW = datetime(2025, 3, 12, 15, 30, 17, 123456, tzinfo=timezone.utc)
SETTINGS = settings(max_examples=200, deadline=None)

STATES = ["online", "offline", "paused", "revoked"]


def _pause(draw_flag: bool):
    return NOW + timedelta(minutes=10) if draw_flag else None


# -- Property 9 ---------------------------------------------------------------------------------------------------

@st.composite
def worker_rows(draw):
    return {"state": draw(st.sampled_from(STATES)), "paused_until": _pause(draw(st.booleans()))}


@SETTINGS
@given(st.lists(worker_rows(), max_size=40))
def test_property_9_online_and_total_worker_counts(workers):
    """**Validates: Requirements 13.2**"""
    counts = ov.worker_counts(workers, NOW)
    assert counts.online == sum(1 for w in workers if w["state"] in ("online", "paused"))
    assert counts.total == sum(1 for w in workers if w["state"] != "revoked")
    assert counts.timed_paused == sum(1 for w in workers if w["state"] != "revoked" and w["paused_until"] is not None)
    assert counts.online <= counts.total


# -- Property 10 --------------------------------------------------------------------------------------------------

@st.composite
def gpus(draw):
    total = draw(st.integers(0, 96))
    return {"name": "g", "vram_total_gb": total, "vram_free_gb": draw(st.integers(0, total))}


@st.composite
def capacity_workers(draw):
    return {
        "id": draw(st.text("abcdef", min_size=1, max_size=4)),
        "name": "w",
        "state": draw(st.sampled_from(STATES)),
        "paused_until": _pause(draw(st.booleans())),
        "hardware": {"gpus": draw(st.lists(gpus(), max_size=4))},
    }


@SETTINGS
@given(st.lists(capacity_workers(), max_size=20))
def test_property_10_vram_card_aggregation(workers):
    """**Validates: Requirements 13.3**"""
    counted = [w for w in workers if w["state"] == "online" and w["paused_until"] is None]
    card = ov.vram_card(workers, NOW)
    assert card.used_gb == sum(g["vram_total_gb"] - g["vram_free_gb"] for w in counted for g in w["hardware"]["gpus"])
    assert card.usable_gb == sum(g["vram_total_gb"] for w in counted for g in w["hardware"]["gpus"])
    assert len(ov.vram_per_worker(workers, NOW)) == len(counted)
    if card.usable_gb > 0:
        assert card.percent == pytest.approx(card.used_gb / card.usable_gb * 100.0)
    else:
        assert card.percent is None


# -- Property 11 --------------------------------------------------------------------------------------------------

@SETTINGS
@given(st.integers(0, 10**6), st.integers(0, 10**6), st.integers(0, 10**6))
def test_property_11_error_rate_formula(done, failed, exceeded):
    """**Validates: Requirements 13.6**"""
    rate = ov.error_rate(done, failed, exceeded)
    ended = done + failed + exceeded
    if ended == 0:
        assert rate is None
    else:
        assert rate == pytest.approx((failed + exceeded) / ended)
        assert 0.0 <= rate <= 1.0


# -- Property 12 --------------------------------------------------------------------------------------------------

_ago = st.integers(0, 3 * 24 * 3600).map(lambda s: NOW - timedelta(seconds=s))
_names = st.sampled_from(["a", "b", "c"])


@st.composite
def snapshots(draw):
    workers = [
        ov.WorkerFact(
            f"w{i}",
            draw(_names),
            draw(st.sampled_from(STATES)),
            draw(st.none() | _ago),
            draw(st.sampled_from(["current", "outdated", "updating", "failed", "rolled_back", "disabled"])),
        )
        for i in range(draw(st.integers(0, 6)))
    ]
    fits = [
        ov.FitFact(f"w{i}", "n", draw(st.sampled_from(["m1", "m2"])), draw(st.sampled_from(["fits", "too_large", "unknown_vram", "offloaded"])), draw(st.none() | _ago))
        for i in range(draw(st.integers(0, 6)))
    ]
    failures = [
        ov.FailureFact(
            draw(st.sampled_from(["operation", "update"])),
            f"w{i}",
            "n",
            draw(st.sampled_from(["failed", "rolled_back", "completed", "cancelled", "current", "updating"])),
            draw(_ago),
            draw(st.none() | st.just("m1")),
            draw(st.none() | st.just("stalled")),
        )
        for i in range(draw(st.integers(0, 6)))
    ]
    queued = [
        ov.QueuedFact(f"m{i}", draw(st.integers(0, 5)), draw(_ago))
        for i in range(draw(st.integers(0, 4)))
    ]
    days = draw(st.none() | st.integers(-5, 90))
    return ov.AlertSnapshot(NOW, workers, fits, failures, queued, days)


def _expected(s: ov.AlertSnapshot):
    """Reference model: the six conditions, written independently of the implementation."""
    out = []
    for w in s.workers:
        if w.state == "offline" and w.last_heartbeat_at is not None:
            gap = NOW - w.last_heartbeat_at
            if timedelta(minutes=5) < gap <= timedelta(hours=24):
                out.append(("worker_offline", "warning"))
        if w.state != "revoked" and w.update_state == "outdated":
            out.append(("outdated_agent", "info"))
    out += [("too_large", "warning") for f in s.fits if f.fit_status in ("too_large", "offloaded")]
    out += [
        ("operation_failed", "warning")
        for x in s.failures
        if x.state in ("failed", "rolled_back") and NOW - x.at <= timedelta(hours=24)
    ]
    out += [("job_queued", "warning") for q in s.queued if q.count > 0 and NOW - q.oldest_created_at > timedelta(minutes=5)]
    if s.certificate_days_left is not None and s.certificate_days_left <= 30:
        out.append(("cert_expiry", "critical" if s.certificate_days_left <= 7 else "warning"))
    return out


@SETTINGS
@given(snapshots())
def test_property_12_alert_derivation_is_pure_and_exhaustive(snapshot):
    """**Validates: Requirements 13.8, 13.9**"""
    everything = ov.all_alerts(snapshot)
    # Exhaustive and exact: the Alerts are exactly the matches of the six conditions, with their severity.
    assert sorted((a.kind, a.severity) for a in everything) == sorted(_expected(snapshot))
    assert all(a.kind in ov.ALERT_KINDS for a in everything)
    # Pure: the same snapshot gives the same ordered list, whatever the order of the input lists.
    assert ov.all_alerts(snapshot) == everything
    reordered = ov.AlertSnapshot(
        snapshot.now,
        list(reversed(snapshot.workers)),
        list(reversed(snapshot.fits)),
        list(reversed(snapshot.failures)),
        list(reversed(snapshot.queued)),
        snapshot.certificate_days_left,
    )
    assert [a.as_json() for a in ov.all_alerts(reordered)] == [a.as_json() for a in everything]
    # Sorted by severity, then newest first; the list shown is the first ten.
    keys = [(ov.SEVERITY_RANK[a.severity], -a.at.timestamp()) for a in everything]
    assert keys == sorted(keys)
    shown = ov.derive_alerts(snapshot)
    assert shown == everything[: ov.MAX_ALERTS] and len(shown) <= ov.MAX_ALERTS


# -- Property 13 --------------------------------------------------------------------------------------------------

@SETTINGS
@given(st.sampled_from(ov.CHART_RANGES), st.integers(0, 10**6).map(lambda s: NOW - timedelta(seconds=s)), st.data())
def test_property_13_chart_time_bucketing(chart_range, now, data):
    """**Validates: Requirements 14.3, 14.4**"""
    width = ov.BUCKET_WIDTH[chart_range]
    buckets = ov.bucket_starts(chart_range, now)
    # Contiguous, strictly increasing, one fixed width.
    assert all(b - a == width for a, b in zip(buckets, buckets[1:]))
    start = ov.window_start(chart_range, now)
    assert buckets[0] == start and buckets[-1] == ov.bucket_for(chart_range, now)
    # Any timestamp of the window is in exactly one bucket, and that bucket is one of the chart.
    stamp = data.draw(st.integers(0, int((now - start) // timedelta(microseconds=1))).map(lambda us: start + timedelta(microseconds=us)))
    bucket = ov.bucket_for(chart_range, stamp)
    assert bucket <= stamp < bucket + width
    assert [b for b in buckets if b <= stamp < b + width] == [bucket]
    # Aligned to the epoch, like ``date_bin`` in the SQL, and idempotent.
    assert (bucket - ov.EPOCH) % width == timedelta(0)
    assert ov.bucket_for(chart_range, bucket) == bucket


def test_bucket_widths_match_the_ranges():
    assert {r: ov.BUCKET_WIDTH[r] for r in ov.CHART_RANGES} == {
        "24h": timedelta(hours=1),
        "7d": timedelta(hours=6),
        "30d": timedelta(days=1),
    }
