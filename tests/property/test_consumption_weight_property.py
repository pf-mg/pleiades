"""The consumption weight follows the rule.

`weight` is 0 when the job runs on the worker of the requester, 1 for the `auto` model and the profile
`multiplier` otherwise. `weighted_tokens` is always `(input + output) * weight`, also on a stored record.

"""

from __future__ import annotations

from datetime import datetime, timezone

from hypothesis import given, settings, strategies as st

from server.quotas.ledger import UsageRecord
from server.quotas.weights import weight, weighted_tokens

_emails = st.sampled_from(["a-USER", "b-USER", "A-USER"])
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
    record = UsageRecord("a-USER", "m", "m", input_tokens, output_tokens, w, datetime.now(timezone.utc))
    assert record.weighted_tokens == expected
    assert weighted_tokens(input_tokens, output_tokens, 0.0) == 0.0
