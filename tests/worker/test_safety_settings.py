"""Worker safety settings: environment, settings file and Gateway ``policy.safety`` (Requirements 5.8, 5.10, 5.11)."""
import logging

import pytest

from cli.safety_settings import SafetySettings

DEFAULTS = SafetySettings()


def test_defaults_match_the_previous_fixed_values():
    assert (DEFAULTS.safety_free_bytes, DEFAULTS.recovery_free_bytes) == (1024**3 // 2, 1024**3)
    assert (DEFAULTS.recovery_readings, DEFAULTS.poll_seconds, DEFAULTS.thermal_limit_c) == (3, 5.0, 85.0)


def test_environment_wins_over_the_settings_file():
    config = {"vram_safety_gb": 0.8, "recovery_readings": 4, "thermal_limit_c": 80}
    s = SafetySettings.from_sources(config, {"PLEIADES_WORKER_VRAM_SAFETY_GB": "0.6", "PLEIADES_WORKER_THERMAL_RESUME_MARGIN_C": "10"})
    assert s.free_vram_safety_gb == 0.6 and s.recovery_readings == 4 and s.thermal_limit_c == 80
    assert s.thermal_resume_margin_c == 10


@pytest.mark.parametrize(
    "env",
    [
        {"PLEIADES_WORKER_VRAM_SAFETY_GB": "abc"},
        {"PLEIADES_WORKER_VRAM_SAFETY_GB": "nan"},
        {"PLEIADES_WORKER_RECOVERY_READINGS": "0"},
        {"PLEIADES_WORKER_RECOVERY_READINGS": "2.5"},
        {"PLEIADES_WORKER_SAFETY_POLL_SECONDS": "1000"},
        {"PLEIADES_WORKER_THERMAL_LIMIT_C": "20"},
        {"PLEIADES_WORKER_THERMAL_RESUME_MARGIN_C": "-1"},
        {"PLEIADES_WORKER_VRAM_SAFETY_GB": "3"},  # not below the default recovery threshold
    ],
)
def test_an_invalid_local_value_falls_back_to_the_default_with_a_log_line(env, caplog):
    with caplog.at_level(logging.WARNING):
        assert SafetySettings.from_sources({}, env) == DEFAULTS
    assert caplog.records


def test_an_invalid_settings_file_value_is_skipped_for_the_next_source():
    assert SafetySettings.from_sources({"recovery_readings": True, "thermal_limit_c": "hot"}, {}) == DEFAULTS


def test_the_gateway_value_wins_over_the_local_one():
    local = SafetySettings.from_sources({}, {"PLEIADES_WORKER_RECOVERY_READINGS": "4", "PLEIADES_WORKER_THERMAL_LIMIT_C": "80"})
    merged = local.with_policy({"recovery_readings": 6, "thermal_limit_c": 90, "resume_margin_c": 8, "safety_poll_s": 2,
                                "free_vram_safety_gb": 1, "free_vram_recovery_gb": 2, "system_reserve_gb": 2.0})
    assert (merged.recovery_readings, merged.thermal_limit_c, merged.thermal_resume_margin_c, merged.poll_seconds) == (6, 90, 8, 2)
    assert (merged.free_vram_safety_gb, merged.free_vram_recovery_gb) == (1, 2)
    assert local.with_policy({}).recovery_readings == 4  # a missing key keeps the local value


def test_invalid_gateway_fields_keep_the_local_value(caplog):
    local = SafetySettings.from_sources({}, {"PLEIADES_WORKER_RECOVERY_READINGS": "4"})
    with caplog.at_level(logging.WARNING):
        merged = local.with_policy({"recovery_readings": 999, "thermal_limit_c": "x", "safety_poll_s": None, "resume_margin_c": 7})
    assert merged.recovery_readings == 4 and merged.thermal_limit_c == 85.0 and merged.thermal_resume_margin_c == 7
    assert len(caplog.records) == 3


def test_inconsistent_gateway_thresholds_keep_the_local_pair():
    local = SafetySettings()
    assert local.with_policy({"free_vram_safety_gb": 3}) == local  # recovery default 1 is not above 3


@pytest.mark.parametrize("policy", [None, "x", [], 5])
def test_a_policy_without_a_safety_object_changes_nothing(policy):
    assert DEFAULTS.with_policy(policy) == DEFAULTS
