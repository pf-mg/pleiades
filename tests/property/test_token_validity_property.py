"""Property 13: Worker_Token validity over time.

**Validates: Requirements 9.4, 9.5**

Random sequences of rotation, promotion, revocation and clock events are applied to a token state that follows the
store semantics. After every event, `token_match` must accept a presented hash exactly when it is held in a slot and
that slot's expiry (when set) is later than the clock.
"""
from __future__ import annotations
import datetime as dt
from hypothesis import given, settings, strategies as st
from server.workers.registry import CURRENT, NEXT, token_match
_T0 = dt.datetime(2030, 1, 1, tzinfo=dt.timezone.utc)
_secs = st.integers(min_value=1, max_value=600)
_event = st.one_of(
    st.tuples(st.just("rotate"), _secs, st.one_of(st.none(), _secs)),
    st.tuples(st.just("promote"), st.just(0), st.just(None)),
    st.tuples(st.just("revoke"), st.just(0), st.just(None)),
    st.tuples(st.just("tick"), _secs, st.just(None)),
)
@given(
    first_expiry=st.one_of(st.none(), _secs),
    events=st.lists(_event, max_size=25),
)
@settings(max_examples=200, deadline=None)
def test_token_validity_over_time(first_expiry, events):
    now = _T0
    issued = ["h0"]
    cur, cur_exp = "h0", None if first_expiry is None else _T0 + dt.timedelta(seconds=first_expiry)
    nxt, nxt_exp = None, None
    revoked = False
    old_hashes: set[str] = set()
    for kind, a, b in events:
        if kind == "tick":
            now += dt.timedelta(seconds=a)
        elif kind == "rotate" and not revoked:
            new = f"h{len(issued)}"
            issued.append(new)
            overlap_end = now + dt.timedelta(seconds=a)
            cur_exp = overlap_end if cur_exp is None else min(cur_exp, overlap_end)
            nxt = new
            nxt_exp = None if b is None else now + dt.timedelta(seconds=b)
        elif kind == "promote" and not revoked and nxt is not None:
            old_hashes.add(cur)
            cur, cur_exp, nxt, nxt_exp = nxt, nxt_exp, None, None
        elif kind == "revoke":
            revoked = True
            cur = nxt = cur_exp = nxt_exp = None
        for h in issued:
            got = token_match(
                h, token_hash=cur, next_token_hash=nxt, token_expires_at=cur_exp, next_token_expires_at=nxt_exp, now=now
            )
            if h == cur and (cur_exp is None or cur_exp > now):
                assert got == CURRENT
            elif h == nxt and (nxt_exp is None or nxt_exp > now):
                assert got == NEXT
            else:
                assert got is None
            if revoked or (h in old_hashes and h not in (cur, nxt)):
                assert got is None
