"""Properties 16 to 19 of worker-model-push-and-panel: the pure rules of the timed pause."""
from __future__ import annotations

import json
import math
from datetime import datetime, timedelta, timezone

from hypothesis import given, settings, strategies as st

from server.workers import pause as server
from worker.cli import pause as worker

ALLOWED = (1800, 3600, 7200, 14400, 28800)
TOKENS = ("30m", "1h", "2h", "4h", "8h")
_SETTINGS = settings(max_examples=200, deadline=None)

TIMES = st.datetimes(min_value=datetime(2001, 1, 1), max_value=datetime(2090, 1, 1), timezones=st.just(timezone.utc))
DURATIONS = st.sampled_from(ALLOWED)
OFFSETS = st.floats(min_value=-3e8, max_value=3e8, allow_nan=False, allow_infinity=False)
ANY_VALUE = st.one_of(
    st.none(), st.booleans(), st.integers(min_value=-(10**6), max_value=10**6), st.floats(allow_nan=True),
    st.text(max_size=8), st.lists(st.integers(), max_size=2), st.sampled_from(ALLOWED),
    st.integers(min_value=28801, max_value=10**9), st.integers(min_value=1790, max_value=1810), st.sampled_from([0, -1800, 1800.0, "1800", "1h"]),
)  # fmt: skip


# Feature: worker-model-push-and-panel, Property 16: Pause duration validation
# **Validates: Requirements 24.1, 24.3, 24.5**
@_SETTINGS
@given(ANY_VALUE)
def test_a_duration_is_accepted_exactly_when_it_is_an_integer_from_30_minutes_to_8_hours(value):
    result = server.validate_pause_duration(value)
    valid = isinstance(value, int) and not isinstance(value, bool) and server.MIN_PAUSE_SECONDS <= value <= server.MAX_PAUSE_SECONDS
    if valid:
        assert result == value
        return
    assert isinstance(result, server.PauseError)
    assert result.code == ("pause_duration_required" if value is None else "invalid_pause_duration")


@_SETTINGS
@given(st.integers(min_value=server.MAX_PAUSE_SECONDS + 1, max_value=10**12))
def test_no_duration_above_the_maximum_is_accepted(value):
    assert server.validate_pause_duration(value) == server.PauseError("invalid_pause_duration")


@_SETTINGS
@given(st.one_of(st.text(max_size=6), st.none(), st.integers(), st.sampled_from(TOKENS + ("30M", "1H", "45m", "9h", "0", "1d", "90", " 1h", "1h "))))
def test_only_the_five_tokens_parse_and_each_one_round_trips(raw):
    seconds = worker.parse_duration_token(raw)
    if raw in TOKENS:
        assert seconds in ALLOWED and worker.format_duration_token(seconds) == raw
    else:
        assert seconds is None


# Feature: worker-model-push-and-panel, Property 17: Pause status and deadline
# **Validates: Requirements 24.4, 24.8, 24.10, 24.11, 24.19**
@_SETTINGS
@given(TIMES, DURATIONS, st.integers(min_value=-10**5, max_value=10**5), st.integers(min_value=0, max_value=10**5))
def test_the_deadline_is_start_plus_duration_and_the_status_follows_the_window(start, duration, delta, step):
    assert server.pause_deadline(start, duration) - start == timedelta(seconds=duration)
    now = start + timedelta(seconds=delta, milliseconds=137)
    status = server.pause_status(start, duration, now)
    deadline = start + timedelta(seconds=duration)
    assert status.active == (start <= now < deadline)
    assert 0 <= status.remaining_seconds <= duration <= server.MAX_PAUSE_SECONDS
    if now >= deadline:
        assert status.remaining_seconds == 0
    later = server.pause_status(start, duration, now + timedelta(seconds=step))
    assert later.remaining_seconds <= status.remaining_seconds


# Feature: worker-model-push-and-panel, Property 18: Gateway clock authority under skew
# **Validates: Requirements 24.16, 24.19, 24.20**
@_SETTINGS
@given(TIMES, DURATIONS, OFFSETS, st.integers(min_value=0, max_value=30000))
def test_the_worker_estimate_equals_the_gateway_value_whatever_the_clock_skew(start, duration, worker_skew, elapsed):
    state = server.PauseState("owner", start, duration, server.pause_deadline(start, duration))
    gateway_at_receipt = start + timedelta(seconds=7)
    local_at_receipt = gateway_at_receipt - timedelta(seconds=worker_skew)
    record = worker.record_from_gateway(
        state.paused_until.isoformat(), duration, gateway_at_receipt.isoformat(), local_at_receipt
    )
    assert record is not None
    gateway_now = gateway_at_receipt + timedelta(seconds=elapsed)
    local_now = local_at_receipt + timedelta(seconds=elapsed)
    assert worker.remaining_seconds(record, local_now) == state.remaining(gateway_now)
    assert worker.pause_active(record, local_now) == state.active(gateway_now)
    # The Gateway value never reads a browser or worker clock: it is a function of the Gateway time alone.
    assert state.body(gateway_now)["remaining_seconds"] == state.remaining(gateway_now)


# Feature: worker-model-push-and-panel, Property 19: Persisted pause record round trip
# **Validates: Requirements 24.16, 24.17**
RECORDS = st.builds(worker.PauseRecord, TIMES, DURATIONS, OFFSETS)


@_SETTINGS
@given(RECORDS)
def test_a_valid_record_survives_serialization_and_a_json_file(record):
    data = worker.serialize_pause_record(record)
    assert worker.parse_pause_record(data) == record
    assert worker.parse_pause_record(json.loads(json.dumps(data))) == record
    assert worker.parse_pause_record(json.dumps(data)) == record


JUNK = st.one_of(
    st.none(), st.booleans(), st.integers(), st.text(max_size=20), st.lists(st.integers(), max_size=3),
    st.dictionaries(st.sampled_from(["until", "duration_seconds", "clock_offset_seconds", "paused"]), st.one_of(st.none(), st.booleans(), st.integers(), st.text(max_size=12)), max_size=4),
)  # fmt: skip


@_SETTINGS
@given(JUNK)
def test_anything_that_is_not_a_whole_valid_record_parses_to_none(raw):
    assert worker.parse_pause_record(raw) is None


@_SETTINGS
@given(RECORDS, st.sampled_from(["missing_until", "missing_duration", "missing_offset", "bad_duration", "bad_until", "naive_until", "nan", "inf", "bool_offset"]))
def test_a_damaged_valid_record_parses_to_none(record, damage):
    data = dict(worker.serialize_pause_record(record))
    match damage:
        case "missing_until":
            del data["until"]
        case "missing_duration":
            del data["duration_seconds"]
        case "missing_offset":
            del data["clock_offset_seconds"]
        case "bad_duration":
            data["duration_seconds"] = 1801
        case "bad_until":
            data["until"] = "tomorrow"
        case "naive_until":
            data["until"] = record.until.replace(tzinfo=None).isoformat()
        case "nan":
            data["clock_offset_seconds"] = math.nan
        case "inf":
            data["clock_offset_seconds"] = math.inf
        case "bool_offset":
            data["clock_offset_seconds"] = True
    assert worker.parse_pause_record(data) is None
