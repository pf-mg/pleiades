"""Safety settings, the ``safety`` object of ``policy``, and ``safety_event`` storage (Requirements 5.8, 5.10, 5.11)."""
from __future__ import annotations

import asyncio
import json
from datetime import datetime, timezone

import pytest
from server.config import ConfigError
from server.workers import protocol as proto
from server.workers.safety import MAX_EVENTS_PER_WORKER, MemorySafetyEventStore, SafetyConfig
from tests.unit.test_worker_hub import Env, hello_ok

NOW = datetime(2030, 1, 1, tzinfo=timezone.utc)


def test_defaults_match_the_design():
    assert SafetyConfig.from_env({}).policy_object() == {
        "system_reserve_gb": 2.0, "min_context": 16384, "context_ceiling": 131072, "thermal_limit_c": 85.0,
        "resume_margin_gb": 0.5, "resume_margin_c": 5.0, "failure_cooldown_s": 300, "settle_s": 30,
        "free_vram_safety_gb": 0.5, "free_vram_recovery_gb": 1.0, "recovery_readings": 3, "safety_poll_s": 5,
    }  # fmt: skip


def test_values_are_read_from_the_environment():
    cfg = SafetyConfig.from_env({"PLEIADES_VRAM_SYSTEM_RESERVE_GB": "3.5", "PLEIADES_WORKER_SETTLE_SECONDS": "0"})
    assert cfg.system_reserve_gb == 3.5 and cfg.settle_s == 0


@pytest.mark.parametrize(
    "name,value",
    [
        ("PLEIADES_VRAM_SYSTEM_RESERVE_GB", "0.1"),
        ("PLEIADES_VRAM_MIN_CONTEXT", "abc"),
        ("PLEIADES_CONTEXT_CEILING", "100"),
        ("PLEIADES_GPU_THERMAL_LIMIT_C", "200"),
        ("PLEIADES_VRAM_RESUME_MARGIN_GB", "nan"),
        ("PLEIADES_GPU_RESUME_MARGIN_C", "-1"),
        ("PLEIADES_FAILURE_COOLDOWN_SECONDS", "1"),
        ("PLEIADES_WORKER_SETTLE_SECONDS", "99999"),
        ("PLEIADES_VRAM_SAFETY_FREE_GB", "0"),
        ("PLEIADES_VRAM_RECOVERY_FREE_GB", "65"),
        ("PLEIADES_VRAM_RECOVERY_READINGS", "0"),
        ("PLEIADES_SAFETY_POLL_SECONDS", "301"),
    ],
)
def test_a_value_out_of_range_names_the_setting(name, value):
    with pytest.raises(ConfigError, match=name):
        SafetyConfig.from_env({name: value})


def test_minimum_context_above_the_ceiling_is_refused():
    with pytest.raises(ConfigError, match="PLEIADES_VRAM_MIN_CONTEXT"):
        SafetyConfig.from_env({"PLEIADES_VRAM_MIN_CONTEXT": "65536", "PLEIADES_CONTEXT_CEILING": "32768"})


def test_recovery_threshold_must_be_above_the_safety_threshold():
    with pytest.raises(ConfigError, match="PLEIADES_VRAM_RECOVERY_FREE_GB"):
        SafetyConfig.from_env({"PLEIADES_VRAM_SAFETY_FREE_GB": "2", "PLEIADES_VRAM_RECOVERY_FREE_GB": "1"})
    cfg = SafetyConfig.from_env({"PLEIADES_VRAM_SAFETY_FREE_GB": "1", "PLEIADES_VRAM_RECOVERY_FREE_GB": "2.5",
                                 "PLEIADES_VRAM_RECOVERY_READINGS": "5", "PLEIADES_SAFETY_POLL_SECONDS": "10"})
    assert (cfg.free_vram_safety_gb, cfg.free_vram_recovery_gb, cfg.recovery_readings, cfg.safety_poll_s) == (1.0, 2.5, 5, 10)


def test_policy_body_carries_the_safety_object_only_when_set():
    safety = SafetyConfig().policy_object()
    assert proto.policy_body([], safety=safety)["safety"] == safety
    assert "safety" not in proto.policy_body([])


def test_the_memory_store_keeps_the_latest_events_per_worker():
    store = MemorySafetyEventStore()

    async def go():
        for i in range(MAX_EVENTS_PER_WORKER + 5):
            await store.record("w1", proto.SafetyEvent("k", None, {"n": i}), NOW)
        await store.record("w2", proto.SafetyEvent("k"), NOW)

    asyncio.run(go())
    assert len(store.events["w1"]) == MAX_EVENTS_PER_WORKER
    assert store.events["w1"][0][1].detail == {"n": 5}
    assert len(store.events["w2"]) == 1


def test_hub_stores_safety_events_and_the_heartbeat_state():
    env = Env()
    events = MemorySafetyEventStore()
    env.hub._safety_events = events
    with env.client:
        token = env.register().token
        with env.connect(token) as ws:
            hello_ok(ws)
            ws.send_text(json.dumps({"type": "safety_event", "kind": "runtime_out_of_memory", "model": "model-a",
                                     "detail": {"context": 32768}}))  # fmt: skip
            ws.send_text(json.dumps({"type": "heartbeat", "safety": {"state": "degraded", "free_vram_gb": 1.5}}))
            ws.send_text(json.dumps({"type": "heartbeat"}))
    (rows,) = events.events.values()
    assert [(e.kind, e.model, dict(e.detail)) for _, e in rows] == [("runtime_out_of_memory", "model-a", {"context": 32768})]
    (row,) = env.store.rows.values()
    assert row.safety_state == "degraded" and row.safety["free_vram_gb"] == 1.5

