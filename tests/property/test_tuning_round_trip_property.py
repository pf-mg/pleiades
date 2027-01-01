"""Applying a tuning change set and reverting it restores the original environment.

Feature: distributed-inference-workers, Property 28: Tuning round trip
**Validates: Requirements 3.6**
"""
from __future__ import annotations

from hypothesis import given, settings, strategies as st

from worker.cli import ollama_tuning as ot

_value = st.text(alphabet="abcxyz019-_.", min_size=1, max_size=8)
_other_names = st.sampled_from(["PATH", "HOME", "OLLAMA_HOST", "OLLAMA_MODELS"])
_initial = st.dictionaries(st.sampled_from([*ot.TUNING_VARIABLES, "PATH", "HOME", "OLLAMA_HOST"]), _value, max_size=6)
_changes = st.dictionaries(st.sampled_from([*ot.TUNING_VARIABLES, "PATH", "OLLAMA_HOST"]), _value, max_size=6)


@settings(max_examples=200, deadline=None)
@given(initial=_initial, changes=_changes)
def test_apply_then_revert_restores_initial_environment(initial, changes):
    env = dict(initial)
    record = ot.apply_change_set(env, changes, opt_in=True)
    # Only tuning variables are touched.
    for name in set(env) | set(initial):
        if name not in ot.TUNING_VARIABLES:
            assert env.get(name) == initial.get(name)
    remaining = ot.revert_change_set(env, record)
    assert env == initial
    assert remaining.variables == {}
    assert remaining.previous == {}


@settings(max_examples=200, deadline=None)
@given(initial=_initial, changes=_changes, first=st.booleans(), owner=_value)
def test_revert_leaves_owner_changed_values_alone(initial, changes, first, owner):
    env = dict(initial)
    record = ot.apply_change_set(env, changes, opt_in=True)
    written = [n for n in record.variables]
    if not written:
        return
    target = written[0 if first else -1]
    if owner == record.variables[target]:
        owner += "_x"
    env[target] = owner
    expected = dict(env)
    remaining = ot.revert_change_set(env, record)
    assert env[target] == owner
    assert set(remaining.variables) == {target}
    for name in written:
        if name != target:
            if name in initial:
                expected[name] = initial[name]
            else:
                expected.pop(name, None)
    assert env == expected


@settings(max_examples=100, deadline=None)
@given(initial=_initial, changes=_changes)
def test_without_opt_in_nothing_changes(initial, changes):
    env = dict(initial)
    record = ot.apply_change_set(env, changes, opt_in=False)
    assert env == initial
    assert record.variables == {}
