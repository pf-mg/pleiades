"""The consumption weight follows the rule.

`weight` is 0 when the job runs on the worker of the requester, 1 for the `auto` model and the profile
`multiplier` otherwise. `weighted_tokens` is always `(input + output) * weight`, also on a stored record.

"""

from __future__ import annotations

from datetime import datetime, timezone

from hypothesis import given, settings, strategies as st

from server.quotas.ledger import UsageRecord
from server.quotas.weights import is_local, same_user, weight, weighted_tokens

_emails = st.sampled_from(["a-USER", "b-USER", "A-USER"])  # stand-ins for canonical user_id values
_owner = st.one_of(st.none(), _emails)
_explicit = st.text(alphabet="abcdefg-.:0123456789", min_size=1, max_size=10).filter(lambda m: m != "auto")
_model = st.one_of(
    st.just("auto"),
    _explicit,
    _explicit.map(lambda m: "minha-gpu/" + m),
)
_multiplier = st.floats(min_value=0.01, max_value=100, allow_nan=False)


@settings(max_examples=100, deadline=None)
@given(email=_emails, model=_model, owner=_owner, multiplier=_multiplier)
def test_weight_follows_the_rule(email: str, model: str, owner, multiplier: float) -> None:
    own = model.startswith("minha-gpu/") or (owner is not None and owner.lower() == email.lower())
    expected = 0.0 if own else (1.0 if model == "auto" else multiplier)
    assert weight(email, model, owner, multiplier) == expected


@settings(max_examples=100, deadline=None)
@given(
    input_tokens=st.integers(0, 10**6),
    output_tokens=st.integers(0, 10**6),
    w=st.one_of(st.just(0.0), st.just(1.0), _multiplier),
)
def test_weighted_tokens_is_total_times_weight(input_tokens: int, output_tokens: int, w: float) -> None:
    expected = (input_tokens + output_tokens) * w
    assert weighted_tokens(input_tokens, output_tokens, w) == expected
    record = UsageRecord("a-user", "a@example", "m", "m", input_tokens, output_tokens, w, datetime.now(timezone.utc))
    assert record.weighted_tokens == expected
    assert weighted_tokens(input_tokens, output_tokens, 0.0) == 0.0

_uuids = st.uuids().map(str)
_case = st.sampled_from([str.lower, str.upper])


@settings(max_examples=100, deadline=None)
@given(
    user=_uuids,
    other=_uuids,
    owner_is_user=st.booleans(),
    has_owner=st.booleans(),
    own_gpu=st.booleans(),
    case=_case,
    model=_explicit,
    multiplier=_multiplier,
)
def test_own_worker_weighting_compares_user_id_not_email(
    user: str, other: str, owner_is_user: bool, has_owner: bool, own_gpu: bool, case, model: str, multiplier: float
) -> None:
    """Feature: quota-identity-hardening, Property 6: Own-worker weighting compares user_id, not e-mail.

    **Validates: Requirements 2.5**
    """
    owner = None if not has_owner else (case(user) if owner_is_user else other)
    requested = ("minha-gpu/" + model) if own_gpu else model
    same = has_owner and owner_is_user or (has_owner and other.lower() == user.lower())
    expected_local = own_gpu or same
    assert same_user(user, owner) == same
    assert is_local(user, requested, owner) == expected_local
    assert weight(user, requested, owner, multiplier) == (0.0 if expected_local else multiplier)
    # a request with no user_id is never local by routing: there is no e-mail fallback
    assert weight(None, model, owner, multiplier) == multiplier