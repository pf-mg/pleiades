"""Property of foreign-model protection (spec distributed-inference-workers)."""
from __future__ import annotations

from hypothesis import given, settings, strategies as st

from worker.cli.vram_policy import may_unload_foreign

NAME = st.text(min_size=1, max_size=12)
MODELS = st.sets(NAME, max_size=6)
IDLE = st.floats(min_value=0, max_value=1e9, allow_nan=False, allow_infinity=False)


# Feature: distributed-inference-workers, Property 8: Foreign models are protected
# **Validates: Requirements 3.3, 3.4**
@settings(max_examples=200, deadline=None)
@given(model=NAME, own=MODELS, idle=IDLE, limit=IDLE)
def test_foreign_model_is_never_unloaded_when_owner_unloading_is_disabled(model, own, idle, limit):
    own = own - {model}
    assert may_unload_foreign(model, own, False, idle, limit) is False


@settings(max_examples=200, deadline=None)
@given(model=NAME, own=MODELS, idle=IDLE, limit=IDLE)
def test_foreign_model_is_unloaded_only_after_the_idle_period(model, own, idle, limit):
    own = own - {model}
    assert may_unload_foreign(model, own, True, idle, limit) is (idle >= limit)


@settings(max_examples=200, deadline=None)
@given(model=NAME, own=MODELS, enabled=st.booleans(), idle=IDLE, limit=IDLE)
def test_own_model_is_not_blocked_by_the_foreign_policy(model, own, enabled, idle, limit):
    assert may_unload_foreign(model, own | {model}, enabled, idle, limit) is True
