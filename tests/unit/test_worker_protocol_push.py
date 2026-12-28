"""Parsers and builders of the model push messages and of ``capabilities`` (spec worker-model-push-and-panel,
Requirements 1.8, 1.9, 8.1, 11.10).
"""
from __future__ import annotations

import pytest

from server.workers import protocol as proto
from server.workers.protocol import ProtocolError

HELLO = {"type": "hello", "version": "1.0", "runtimes": ["ollama"], "models": [], "mode": "strict"}


# --- hello capabilities -------------------------------------------------------------------------


def test_capabilities_are_parsed_into_a_set_and_the_missing_ones_are_named_in_order():
    full = proto.parse_hello({**HELLO, "capabilities": ["timed_pause", "model_push", "auto_update", "extra"]})
    assert full.capabilities == frozenset({"timed_pause", "model_push", "auto_update", "extra"})
    assert proto.missing_capabilities(full) == ()
    partial = proto.parse_hello({**HELLO, "capabilities": ["auto_update"]})
    assert proto.missing_capabilities(partial) == ("model_push", "timed_pause")
    assert proto.missing_capabilities(proto.parse_hello(HELLO)) == proto.REQUIRED_CAPABILITIES


def test_the_refusal_reason_names_the_code_and_the_version():
    assert proto.agent_too_old_reason(proto.parse_hello({**HELLO, "version": "0.9"})) == "agent_too_old version=0.9"
    assert proto.agent_too_old_reason(proto.parse_hello({**HELLO, "version": None})) == "agent_too_old version=unknown"
    assert len(proto.agent_too_old_reason(proto.parse_hello({**HELLO, "version": "v" * 99})).encode()) <= 123


def test_capabilities_are_cut_at_twenty_entries_of_fifty_characters():
    parsed = proto.parse_capabilities([f"c{i}" for i in range(30)] + ["x" * 80])
    assert len(parsed) == 20
    assert proto.parse_capabilities(["y" * 80]) == frozenset({"y" * 50})
    assert proto.parse_capabilities(["  ", "a "]) == frozenset({"a"})


@pytest.mark.parametrize("bad", ["model_push", {"model_push": True}, 5, [1], [None], [["x"]]])
def test_malformed_capabilities_are_a_protocol_error(bad):
    with pytest.raises(ProtocolError):
        proto.parse_hello({**HELLO, "capabilities": bad})


def test_the_version_is_cut_at_fifty_characters():
    assert len(proto.parse_hello({**HELLO, "version": "v" * 80}).version) == 50


# --- hello inventory and disk ----------------------------------------------------------------------


def test_the_installed_inventory_of_hello_accepts_objects_and_bare_names():
    hello = proto.parse_hello({**HELLO, "installed": [{"name": "a:1", "size_bytes": 5}, "b:2", {"name": "a:1", "size_bytes": 9}]})
    assert hello.installed == (proto.InstalledModel("a:1", 9), proto.InstalledModel("b:2", None))
    assert proto.parse_hello(HELLO).installed is None
    assert proto.parse_hello({**HELLO, "installed": []}).installed == ()


@pytest.mark.parametrize("bad", ["a:1", {"name": "a:1"}, [5], [{"size_bytes": 3}], [{"name": "a", "size_bytes": -1}], [{"name": "a", "size_bytes": "x"}]])
def test_a_malformed_inventory_is_a_protocol_error(bad):
    with pytest.raises(ProtocolError):
        proto.parse_installed(bad)


def test_the_free_disk_is_kept_in_the_hardware_only_when_it_is_a_size():
    assert proto.clean_hardware({"disk_free_bytes": 123})["disk_free_bytes"] == 123
    assert "disk_free_bytes" not in proto.clean_hardware({"gpus": []})
    for bad in (-1, "5", 1.5, True):
        with pytest.raises(ProtocolError):
            proto.clean_hardware({"disk_free_bytes": bad})


# --- builders ---------------------------------------------------------------------------------------


def test_the_server_messages():
    assert proto.model_push_message("qwen3:8b") == {"type": "model_push", "model": "qwen3:8b"}
    assert proto.model_push_message("qwen3:8b", "mirror.internal:5000") == {
        "type": "model_push", "model": "qwen3:8b", "mirror": "mirror.internal:5000",
    }  # fmt: skip
    assert proto.model_push_cancel_message("a:1") == {"type": "model_push_cancel", "model": "a:1"}
    assert proto.model_remove_message("a:1") == {"type": "model_remove", "model": "a:1"}


def test_the_policy_body_carries_the_mirror_host_only_when_one_is_configured():
    assert proto.policy_body([{"model": "m"}]) == {"models": [{"model": "m"}], "auto_update_enabled": True}
    body = proto.policy_body([], registry_mirror="mirror.internal", auto_update_enabled=False)
    assert body == {"models": [], "auto_update_enabled": False, "registry_mirror": "mirror.internal"}


def test_the_message_types_are_distinct_snake_case_strings():
    names = [
        proto.MODEL_PUSH, proto.MODEL_PUSH_PROGRESS, proto.MODEL_PUSH_RESULT, proto.MODEL_PUSH_CANCEL,
        proto.MODEL_REMOVE, proto.MODEL_REMOVE_RESULT, proto.AGENT_UPDATE_STATUS,
    ]  # fmt: skip
    assert len(set(names)) == 7 and all(n == n.lower() and " " not in n for n in names)


# --- messages from the worker -------------------------------------------------------------------


def test_progress_is_parsed_and_the_done_figure_never_passes_the_total():
    assert proto.parse_model_push_progress({"model": "a:1", "bytes_done": 5, "bytes_total": 10}) == proto.ModelPushProgress("a:1", 5, 10)
    assert proto.parse_model_push_progress({"model": "a:1", "bytes_done": 15, "bytes_total": 10}).bytes_done == 10
    assert proto.parse_model_push_progress({"model": "a:1", "bytes_done": 7, "bytes_total": 0}).bytes_done == 7


@pytest.mark.parametrize(
    "message",
    [
        {"bytes_done": 1, "bytes_total": 2},
        {"model": "a:1", "bytes_total": 2},
        {"model": "a:1", "bytes_done": 1},
        {"model": "a:1", "bytes_done": -1, "bytes_total": 2},
        {"model": "a:1", "bytes_done": "1", "bytes_total": 2},
        {"model": "a:1", "bytes_done": True, "bytes_total": 2},
        {"model": "a:1", "bytes_done": 1.5, "bytes_total": 2},
        {"model": "", "bytes_done": 1, "bytes_total": 2},
        {"model": 5, "bytes_done": 1, "bytes_total": 2},
    ],
)
def test_malformed_progress_is_a_protocol_error(message):
    with pytest.raises(ProtocolError):
        proto.parse_model_push_progress(message)


def test_push_results():
    done = proto.parse_model_push_result({"model": "a:1", "status": "completed", "size_bytes": 9, "installed": [{"name": "a:1", "size_bytes": 9}]})
    assert (done.status, done.size_bytes, done.code) == ("completed", 9, None)
    assert done.installed == (proto.InstalledModel("a:1", 9),)
    failed = proto.parse_model_push_result({"model": "a:1", "status": "failed", "code": "stalled"})
    assert (failed.status, failed.code, failed.installed) == ("failed", "stalled", None)
    assert proto.parse_model_push_result({"model": "a:1", "status": "cancelled"}).status == "cancelled"


@pytest.mark.parametrize(
    "message",
    [
        {"model": "a:1"},
        {"model": "a:1", "status": "maybe"},
        {"model": "a:1", "status": "completed", "size_bytes": -5},
        {"model": "a:1", "status": "completed", "installed": "x"},
        {"status": "completed"},
        {"model": "a:1", "status": "failed", "code": 5},
    ],
)
def test_malformed_push_results_are_a_protocol_error(message):
    with pytest.raises(ProtocolError):
        proto.parse_model_push_result(message)


def test_remove_results_allow_only_completed_and_failed():
    assert proto.parse_model_remove_result({"model": "a:1", "status": "completed"}).status == "completed"
    busy = proto.parse_model_remove_result({"model": "a:1", "status": "failed", "code": "model_busy"})
    assert (busy.status, busy.code) == ("failed", "model_busy")
    for bad in ({"model": "a:1", "status": "cancelled"}, {"model": "a:1"}, {"status": "completed"}):
        with pytest.raises(ProtocolError):
            proto.parse_model_remove_result(bad)


def test_agent_update_status():
    status = proto.parse_agent_update_status({"state": "updating", "target_version": "2.0", "result": "ok", "code": "x"})
    assert (status.state, status.target_version, status.result, status.code) == ("updating", "2.0", "ok", "x")
    assert proto.parse_agent_update_status({"state": "current"}) == proto.AgentUpdateStatus("current")
    for bad in ({}, {"state": "outdated"}, {"state": 5}, {"state": "failed", "target_version": 3}):
        with pytest.raises(ProtocolError):
            proto.parse_agent_update_status(bad)
