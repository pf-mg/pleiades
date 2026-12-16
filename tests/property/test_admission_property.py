"""Admission and priority equal the reference model.

For any state (usage and limits per window, idle hardware, `reject` or `wait` mode), `admit` returns the decision
of the reference model. Delivery order puts the jobs of people inside the quota before the over-quota jobs of the
same model.

"""

from __future__ import annotations

import math

from hypothesis import given, settings, strategies as st

from server.quotas.admission import (
    LOW,
    MODE_REJECT,
    MODE_WAIT,
    NORMAL,
    REJECT,
    WAIT_LOW,
    AdmissionState,
    WindowState,
    admit,
)
from server.scheduler.queue import LOW_PRIORITY, NORMAL_PRIORITY, OWNER_PRIORITY

_window = st.builds(
    WindowState,
    used=st.integers(0, 1000).map(float),
    limit=st.one_of(st.none(), st.integers(1, 1000).map(float)),
    frees_in=st.floats(min_value=0, max_value=10**6, allow_nan=False),
)
_state = st.builds(
    AdmissionState,
    windows=st.fixed_dictionaries({"5h": _window, "week": _window, "month": _window}),
    idle_hardware=st.booleans(),
    mode=st.sampled_from([MODE_REJECT, MODE_WAIT]),
    wait_seconds=st.floats(min_value=0, max_value=600, allow_nan=False),
)


def _reference(state: AdmissionState):
    exceeded = [w for w in state.windows.values() if w.limit is not None and w.used >= w.limit]
    if not exceeded:
        return NORMAL, 0, None
    retry = max(60, math.ceil(max(w.frees_in for w in exceeded)))
    if state.idle_hardware:
        return LOW, 10, retry
    return (WAIT_LOW if state.mode == MODE_WAIT else REJECT), 10, retry


@settings(max_examples=100, deadline=None)
@given(state=_state)
def test_admit_equals_the_reference_model(state: AdmissionState) -> None:
    kind, priority, retry_after = _reference(state)
    result = admit(state)
    assert (result.kind, result.priority, result.retry_after) == (kind, priority, retry_after)
    assert (result.wait_seconds is not None) == (kind == WAIT_LOW)
    if kind == WAIT_LOW:
        assert result.wait_seconds == state.wait_seconds


@settings(max_examples=100, deadline=None)
@given(inside=st.lists(_state, min_size=1, max_size=6), over=st.lists(_state, min_size=1, max_size=6))
def test_inside_quota_jobs_are_delivered_before_over_quota_jobs(inside, over) -> None:
    jobs = []
    for order, state in enumerate(inside + over):
        decision = admit(state)
        jobs.append((decision.priority, order, decision.kind))
    # The queue delivers by (priority, arrival). Over-quota jobs that were queued first still come after.
    delivered = sorted(jobs)
    kinds = [kind for _, _, kind in delivered]
    last_normal = max((i for i, k in enumerate(kinds) if k == NORMAL), default=-1)
    first_low = min((i for i, k in enumerate(kinds) if k != NORMAL), default=len(kinds))
    assert last_normal < first_low
    assert OWNER_PRIORITY < NORMAL_PRIORITY < LOW_PRIORITY
