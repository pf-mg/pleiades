"""Properties of the pure Owner-use decisions (spec worker-ollama-runtime-tuning)."""
from __future__ import annotations
from hypothesis import given, settings, strategies as st
from worker.cli import owner_use as ou

NAMES = st.sampled_from(["a", "b", "c", "d", "e", "f"])
NAME_SETS = st.frozensets(NAMES, max_size=6)
TIMES = st.floats(min_value=0, max_value=1e6, allow_nan=False, allow_infinity=False)
DURATIONS = st.floats(min_value=0, max_value=5000, allow_nan=False, allow_infinity=False)
EXPIRES = st.sampled_from(["t1", "t2", "t3"])
INFOS = st.builds(ou.LoadedInfo, st.floats(0, 40), st.floats(0, 40), EXPIRES)
LOADED = st.one_of(st.none(), st.dictionaries(NAMES, INFOS, max_size=6))
GPU = st.one_of(st.none(), st.lists(st.floats(0, 100, allow_nan=False), max_size=3).map(tuple))
OBS = st.builds(ou.Observation, LOADED, GPU, st.booleans())
STATES = st.builds(
    ou.ActivityState, TIMES, NAME_SETS, st.dictionaries(NAMES, EXPIRES, max_size=6),
    st.lists(NAMES, max_size=4, unique=True).map(tuple),
)


def _expected_activity(prev, obs, allocated):
    """Independent restatement of the activity signs of Requirement 10.2 and 10.5."""
    if obs.loaded is None or obs.gpu_utilization is None:
        if prev.last_foreign:
            return True
    if obs.gpu_utilization is not None and not obs.pleiades_busy and any(u >= 5 for u in obs.gpu_utilization):
        return True
    if obs.loaded is not None:
        foreign = [m for m in obs.loaded if m not in allocated]
        if any(m not in prev.last_foreign for m in foreign):
            return True
        if any(m in prev.last_expires and prev.last_expires[m] != obs.loaded[m].expires_at for m in foreign):
            return True
    return False


# Feature: worker-ollama-runtime-tuning, Property 8: Owner activity time never moves back
# **Validates: Requirements 10.1, 10.2, 10.4, 10.5**
@settings(max_examples=100, deadline=None)
@given(STATES, OBS, NAME_SETS, DURATIONS)
def test_activity_never_moves_back(prev, obs, allocated, delta):
    now = prev.last_activity + delta
    new = ou.update_activity(prev, obs, allocated, now)
    assert new.last_activity >= prev.last_activity
    expected = now if _expected_activity(prev, obs, allocated) else prev.last_activity
    assert new.last_activity == expected


@settings(max_examples=100, deadline=None)
@given(STATES, OBS, NAME_SETS, DURATIONS)
def test_activity_with_clock_regression_keeps_previous(prev, obs, allocated, delta):
    new = ou.update_activity(prev, obs, allocated, prev.last_activity - delta)
    assert new.last_activity >= prev.last_activity


SWAP_ARGS = st.tuples(
    NAME_SETS, NAME_SETS, NAME_SETS, st.lists(NAMES, max_size=5, unique=True),
    TIMES, DURATIONS, st.floats(1, 2000), st.one_of(st.none(), TIMES), st.floats(1, 2000), st.booleans(),
)


def _decide(args, now=None):
    loaded, allocated, busy, restore, last_activity, delta, idle, last_swap, min_interval, paused = args
    t = last_activity + delta if now is None else now
    return ou.decide_swap(loaded, allocated, busy, restore, last_activity, t, idle, last_swap, min_interval, paused)


# Feature: worker-ollama-runtime-tuning, Property 9: Swap decision safety
# **Validates: Requirements 9.3, 11.2, 11.3, 11.4, 11.5, 11.6, 11.7, 11.8**
@settings(max_examples=200, deadline=None)
@given(SWAP_ARGS)
def test_swap_decision_safety(args):
    loaded, allocated, busy, restore, last_activity, delta, idle, last_swap, min_interval, paused = args
    now = last_activity + delta
    d = _decide(args)
    foreign = {m for m in loaded if m not in allocated}
    if paused or not foreign:
        assert d.action is ou.Action.KEEP
    if d.action is ou.Action.UNLOAD_AND_RESTORE:
        assert not paused
        assert now - last_activity >= idle
        assert not (set(busy) & set(allocated))
        assert last_swap is None or now - last_swap >= min_interval
        assert set(d.unload) == foreign and not (set(d.unload) & set(allocated))
        assert set(d.restore) <= set(allocated)
    else:
        assert d.unload == () and d.restore == ()


# Feature: worker-ollama-runtime-tuning, Property 10: Swap decision is monotonic in time
# **Validates: Requirements 11.4, 11.6, 11.7**
@settings(max_examples=100, deadline=None)
@given(SWAP_ARGS, DURATIONS)
def test_swap_decision_monotonic_in_time(args, extra):
    t1 = args[4] + args[5]
    if _decide(args, t1).action is ou.Action.UNLOAD_AND_RESTORE:
        assert _decide(args, t1 + extra).action is ou.Action.UNLOAD_AND_RESTORE


# Feature: worker-ollama-runtime-tuning, Property 11: Applying a swap is idempotent
# **Validates: Requirements 11.7, 11.9**
@settings(max_examples=100, deadline=None)
@given(SWAP_ARGS)
def test_applying_a_swap_is_idempotent(args):
    loaded, allocated, busy, restore, last_activity, delta, idle, _last_swap, min_interval, paused = args
    now = last_activity + delta
    d = _decide(args)
    if d.action is not ou.Action.UNLOAD_AND_RESTORE:
        return
    after = (set(loaded) - set(d.unload)) | set(d.restore)
    again = ou.decide_swap(after, allocated, busy, restore, last_activity, now, idle, now, min_interval, paused)
    assert again.action is not ou.Action.UNLOAD_AND_RESTORE
    assert again.unload == ()


# Feature: worker-ollama-runtime-tuning, Property 12: Capacity is zero while the Owner, a swap or a pause holds
# **Validates: Requirements 12.1, 12.2, 12.3, 12.7**
@settings(max_examples=100, deadline=None)
@given(st.booleans(), st.booleans(), st.booleans(), st.integers(-3, 20), st.integers(0, 20))
def test_capacity_zero_while_held(paused, owner_use, swapping, free_slots, running):
    cap = ou.ready_capacity(paused, owner_use, swapping, free_slots, running)
    if paused or owner_use or swapping:
        assert cap == 0
    else:
        assert cap == max(0, free_slots - running)


def test_owner_sequence_example():
    """Owner loads an embedding model, idle limit passes, swap restores the chat model."""
    allocated = {"chat"}
    st0 = ou.ActivityState(0.0)
    st0 = ou.update_activity(st0, ou.Observation({"chat": ou.LoadedInfo(5, 5, "far")}, (0.0,), False), allocated, 1.0)
    assert st0.restore_set == ("chat",)
    st1 = ou.update_activity(st0, ou.Observation({"emb": ou.LoadedInfo(1, 1, "far")}, (0.0,), False), allocated, 10.0)
    assert st1.last_activity == 10.0 and st1.restore_set == ("chat",)
    loaded = {"emb"}
    assert ou.decide_swap(loaded, allocated, (), st1.restore_set, 10.0, 609.0, 600, None, 300, False).action is ou.Action.WAIT
    d = ou.decide_swap(loaded, allocated, (), st1.restore_set, 10.0, 610.0, 600, None, 300, False)
    assert (d.action, d.unload, d.restore) == (ou.Action.UNLOAD_AND_RESTORE, ("emb",), ("chat",))
    assert ou.decide_swap(loaded, allocated, (), st1.restore_set, 10.0, 700.0, 600, None, 300, True).action is ou.Action.KEEP
    assert ou.ready_capacity(False, True, False, 2, 0) == 0
