"""Property test of ``allocation_policy``.

Allocation policy by actor and model state.
"""

from __future__ import annotations

from hypothesis import given, settings, strategies as st

from server.governance.allocation import (
    ACTOR_NOT_ALLOWED,
    ADMIN,
    MODEL_BLOCKED,
    NOT_AVAILABLE,
    OWNER,
    allocation_policy,
)
from server.governance.catalog import ModelState

_MODELS = st.sampled_from(["m1", "m2", "m3", "m4", "m5", "m6"])
_STATE = st.one_of(st.none(), st.sampled_from(list(ModelState)))
_ACTOR = st.sampled_from([ADMIN, OWNER, "user", "service", ""])


@st.composite
def _scenario(draw):
    models = draw(st.lists(_MODELS, max_size=8))
    states = {m: draw(_STATE) for m in ["m1", "m2", "m3", "m4", "m5", "m6"]}
    as_str = draw(st.booleans())
    if as_str:
        states = {m: (s.value if s is not None else None) for m, s in states.items()}
    reasons = {m: f"why-{m}" for m in models if draw(st.booleans())}
    return draw(_ACTOR), draw(st.booleans()), models, states, reasons


def _val(s):
    return None if s is None else getattr(s, "value", s)


@settings(max_examples=100, deadline=None)
@given(_scenario())
def test_allocation_policy_by_actor_and_state(scn):
    actor, personal, models, states, reasons = scn
    res = allocation_policy(actor, personal, models, states, reasons)
    names = set(models)
    st_of = {m: _val(states.get(m)) for m in names}

    assert res.allowed == (not res.refusals)

    if actor == ADMIN and not personal:
        # 2.1, 2.2: shared worker, Admin, every model must be available.
        bad = {m for m in names if st_of[m] != "available"}
        assert {r.model for r in res.refusals} == bad
        assert all(r.code == NOT_AVAILABLE for r in res.refusals)
        assert all(r.state == st_of[r.model] and r.reason == reasons.get(r.model, "") for r in res.refusals)
        assert res.requests == ()
    elif actor == ADMIN and personal:
        assert res.allowed and res.requests == ()
    elif actor == OWNER and personal:
        refused = {m for m in names if st_of[m] in ("blocked", "unavailable")}
        if refused:
            # 3.2, 4.5: blocked/unavailable refuse the whole allocation with model and reason.
            assert not res.allowed
            assert {r.model for r in res.refusals} == refused
            assert all(r.code == MODEL_BLOCKED for r in res.refusals)
            assert all(r.state == st_of[r.model] and r.reason == reasons.get(r.model, "") for r in res.refusals)
            assert res.requests == ()
        else:
            # 4.1: unknown and pending_approval become Model_Requests; the rest pass.
            assert res.allowed
            assert set(res.requests) == {m for m in names if st_of[m] in (None, "pending_approval")}
    else:
        # 3.7: any other actor, or an Owner on a worker that is not theirs.
        assert not res.allowed
        assert [r.code for r in res.refusals] == [ACTOR_NOT_ALLOWED]
        assert res.requests == ()
