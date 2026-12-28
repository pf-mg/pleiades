"""Concrete examples of the pure model push rules (the properties cover the general case)."""
from __future__ import annotations

import pytest

from server.governance.allocation import ACTIVE, PENDING_OWNER, Allocation
from server.governance.fit import FITS, TOO_LARGE, UNKNOWN_VRAM
from server.workers.model_push import (
    Accepted,
    OverrideRequired,
    PushEvent,
    Refused,
    accept_pending,
    disk_verdict,
    fit_status,
    is_cloud_reference,
    next_operation_state,
    parse_model_reference,
    pending_models,
    push_preflight_verdict,
    replace_allocation,
)
from server.workers.model_registry import VramEstimate

GB = 1024**3


@pytest.mark.parametrize("ref", ["qwen3:8b", "library/llama3.2:3b", "nomic-embed-text", "user/model:Q4_K_M", "a.b_c-d:1.0"])
def test_valid_references(ref):
    parsed = parse_model_reference(ref)
    assert parsed is not None and str(parsed) == ref


@pytest.mark.parametrize(
    "ref", ["", " qwen3", "Qwen3:8b", "qwen3:", ":8b", "a/b/c", "qwen3@sha256:ab", "https://x/y", "a..b", "-a", "a b", "a" * 201, "a\n"]
)
def test_invalid_references(ref):
    assert parse_model_reference(ref) is None


def test_reference_parts():
    parsed = parse_model_reference("someone/model:7b")
    assert (parsed.namespace, parsed.name, parsed.tag) == ("someone", "model", "7b")


def test_cloud_references():
    assert is_cloud_reference("gpt-oss:120b-cloud") and is_cloud_reference("x:CLOUD") and not is_cloud_reference("cloud:7b")


def test_fit_and_disk_examples():
    assert fit_status(VramEstimate(8, "registry"), 12, True) == FITS
    assert fit_status(VramEstimate(13, "registry"), 12, True) == TOO_LARGE
    assert fit_status(None, 12, True) == UNKNOWN_VRAM
    assert fit_status(VramEstimate(1, "registry"), 0, False) == TOO_LARGE
    assert disk_verdict(5 * GB, 15 * GB, 10 * GB).status == "ok"
    assert disk_verdict(5 * GB + 1, 15 * GB, 10 * GB).status == "insufficient"


def test_preflight_order_and_override():
    ok = disk_verdict(1, 100 * GB, 10 * GB)
    full = disk_verdict(100 * GB, 100 * GB, 10 * GB)
    # the first failing check wins, in the documented order
    assert push_preflight_verdict("bad ref", "blocked", TOO_LARGE, None) == Refused("invalid_model_reference")
    assert push_preflight_verdict("x:cloud", "blocked", FITS, full) == Refused("cloud_model")
    assert push_preflight_verdict("x:1", "blocked", FITS, full) == Refused("model_not_allowed")
    assert push_preflight_verdict("x:1", "available", FITS, None) == Refused("disk_unknown")
    assert push_preflight_verdict("x:1", "available", TOO_LARGE, full) == Refused("insufficient_disk")
    # a model the Catalog does not know is allowed
    assert push_preflight_verdict("x:1", None, FITS, ok) == Accepted(())
    assert push_preflight_verdict("x:1", "pending_approval", TOO_LARGE, ok) == OverrideRequired(("too_large",))
    assert push_preflight_verdict("x:1", "available", TOO_LARGE, ok, frozenset({"too_large"})) == Accepted(("too_large",))
    assert push_preflight_verdict("x:1", "available", UNKNOWN_VRAM, ok, frozenset({"too_large"})) == OverrideRequired(("unknown_vram",))
    assert push_preflight_verdict("x:1", "available", TOO_LARGE, ok, has_gpu=False) == OverrideRequired(("no_gpu",))
    assert push_preflight_verdict("x:1", "available", FITS, ok, downloadable=False) == Refused("cloud_model")


def test_the_five_minute_stall_and_four_hour_timeout():
    stall = lambda s: next_operation_state("downloading", PushEvent("idle"), s)
    assert stall(299).state == "downloading"
    assert (stall(300).state, stall(300).code) == ("failed", "stalled")
    assert next_operation_state("downloading", PushEvent("tick"), 14399).state == "downloading"
    assert next_operation_state("downloading", PushEvent("tick"), 14400).code == "timeout"


def test_disconnect_reconnect_within_the_window_resends_at_most_three_times():
    state, retries = "downloading", 0
    for expected_retries in (1, 2, 3):
        state = next_operation_state(state, PushEvent("disconnect")).state
        assert state == "interrupted"
        out = next_operation_state(state, PushEvent("reconnect"), 60, retries)
        assert (out.state, out.resend, out.retries) == ("requested", True, expected_retries)
        state, retries = out.state, out.retries
    state = next_operation_state(state, PushEvent("restart")).state
    out = next_operation_state(state, PushEvent("reconnect"), 60, retries)
    assert (out.state, out.code, out.resend) == ("failed", "worker_lost", False)


def test_reconnect_after_the_window_and_the_sweep_fail_with_worker_lost():
    assert next_operation_state("interrupted", PushEvent("reconnect"), 1801, 0).code == "worker_lost"
    assert next_operation_state("interrupted", PushEvent("sweep"), 1800, 0).state == "interrupted"
    assert next_operation_state("interrupted", PushEvent("sweep"), 1801, 0).code == "worker_lost"


def test_cancel_and_worker_failure_codes():
    assert next_operation_state("interrupted", PushEvent("cancel")).state == "cancelled"
    assert next_operation_state("requested", PushEvent("failed", "stalled")).code == "stalled"
    assert next_operation_state("completed", PushEvent("cancel")).state == "completed"


def rows(*pairs):
    return tuple(Allocation("w", model, "x", state) for model, state in pairs)


def test_admin_replacement_drops_pending_rows_and_other_models():
    current = rows(("old", ACTIVE), ("waiting", PENDING_OWNER), ("keep", ACTIVE))
    result = replace_allocation(current, {"keep", "new"}, "admin", requested_by="admin@example")
    assert [(a.model, a.state, a.requested_by) for a in result] == [("keep", ACTIVE, "admin@example"), ("new", ACTIVE, "admin@example")]
    assert pending_models(current) == ("waiting",)


def test_accept_pending_moves_rows_and_is_a_noop_without_any():
    current = rows(("a", ACTIVE), ("b", PENDING_OWNER))
    assert [a.state for a in accept_pending(current)] == [ACTIVE, ACTIVE]
    done = rows(("a", ACTIVE))
    assert accept_pending(done) == done
    assert accept_pending(()) == ()


def test_replace_allocation_refuses_an_unknown_actor():
    with pytest.raises(ValueError):
        replace_allocation((), {"a"}, "someone")
