"""Property of the safety state machine (spec distributed-inference-workers)."""
from __future__ import annotations

from hypothesis import given, settings, strategies as st

from worker.cli.vram_policy import SafetyConfig, SafetyMachine

BYTES = st.integers(min_value=0, max_value=10**12)


@st.composite
def configs(draw):
    safety = draw(st.integers(min_value=0, max_value=10**11))
    recovery = safety + draw(st.integers(min_value=1, max_value=10**11))
    readings = draw(st.integers(min_value=1, max_value=6))
    return SafetyConfig(safety, recovery, readings)


@st.composite
def scenarios(draw):
    cfg = draw(configs())
    # Bias readings around the two thresholds so every region is exercised.
    near = st.integers(min_value=max(0, cfg.safety_free_bytes - 5), max_value=cfg.recovery_free_bytes + 5)
    reading = st.one_of(near, BYTES)
    return cfg, draw(st.lists(reading, max_size=40))


# Feature: distributed-inference-workers, Property 7: Safety state machine
# **Validates: Requirements 5.8**
@settings(max_examples=200, deadline=None)
@given(scenario=scenarios())
def test_safety_state_machine(scenario):
    cfg, readings = scenario
    machine = SafetyMachine(cfg)
    assert machine.state == "ok" and machine.accepts_jobs

    streak = 0  # consecutive readings at or above the recovery threshold since the last non-recovery reading
    for free in readings:
        prev = machine
        machine = prev.observe(free)
        streak = streak + 1 if free >= cfg.recovery_free_bytes else 0

        # Below the safety threshold: always degraded.
        if free < cfg.safety_free_bytes:
            assert machine.state == "degraded"
        # Jobs are accepted only in ok.
        assert machine.accepts_jobs == (machine.state == "ok")
        # A non-ok state returns to ok only through enough consecutive recovery readings.
        if prev.state != "ok" and machine.state == "ok":
            assert free >= cfg.recovery_free_bytes
            assert streak >= cfg.recovery_readings
        # A reading at or above the safety threshold never degrades a healthy machine.
        if prev.state == "ok" and free >= cfg.safety_free_bytes:
            assert machine.state == "ok"
        # While not ok, readings below the recovery threshold keep it not ok.
        if prev.state != "ok" and free < cfg.recovery_free_bytes:
            assert machine.state != "ok"


@st.composite
def thermal_scenarios(draw):
    cfg = draw(configs())
    limit = draw(st.integers(min_value=50, max_value=110))
    margin = draw(st.integers(min_value=0, max_value=40))
    cfg = SafetyConfig(cfg.safety_free_bytes, cfg.recovery_free_bytes, cfg.recovery_readings, float(limit), float(margin))
    temperature = st.one_of(st.none(), st.integers(min_value=limit - margin - 3, max_value=limit + 3), st.integers(0, 130))
    readings = st.tuples(st.one_of(st.integers(cfg.safety_free_bytes - 5, cfg.recovery_free_bytes + 5).map(lambda v: max(0, v)), BYTES), temperature)
    return cfg, draw(st.lists(readings, max_size=40))


# Feature: distributed-inference-workers, Property 7: Safety state machine (thermal limit with hysteresis)
# **Validates: Requirements 5.8, 5.10**
@settings(max_examples=200, deadline=None)
@given(scenario=thermal_scenarios())
def test_safety_state_machine_with_a_thermal_limit(scenario):
    cfg, readings = scenario
    machine = SafetyMachine(cfg)
    streak = 0  # consecutive readings that satisfy both the recovery memory and the resume temperature
    for free, temp in readings:
        prev = machine
        machine = prev.observe(free, temp)
        cool = temp is None or temp <= cfg.thermal_resume_c
        streak = streak + 1 if free >= cfg.recovery_free_bytes and cool else 0

        # Above the thermal limit or below the safety threshold: always degraded.
        if temp is not None and temp > cfg.thermal_limit_c:
            assert machine.state == "degraded" and machine.cause == "thermal"
        elif free < cfg.safety_free_bytes:
            assert machine.state == "degraded"
        assert machine.accepts_jobs == (machine.state == "ok")
        # Recovery needs a cool enough reading and enough consecutive good readings.
        if prev.state != "ok" and machine.state == "ok":
            assert free >= cfg.recovery_free_bytes and cool
            assert streak >= cfg.recovery_readings
        # A reading inside the thermal hysteresis band gives no progress toward recovery.
        if prev.state != "ok" and not cool:
            assert machine.state != "ok"
        # A healthy machine stays healthy under the limit.
        if prev.state == "ok" and free >= cfg.safety_free_bytes and not (temp is not None and temp > cfg.thermal_limit_c):
            assert machine.state == "ok"