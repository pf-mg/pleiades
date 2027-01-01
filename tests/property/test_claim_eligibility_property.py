"""Claim eligibility.

*For any* worker (owner, sharing), model row (Fit_Status, Catalog state) and job (model name with or without
``minha-gpu/``, requester User_Id), ``claim_eligible`` is true only when the model has Fit_Status ``fits``, and a
``pending_approval`` model is served only as ``minha-gpu/<model>`` requested by the worker's Owner. The Owner is the
``owner_user_id`` of the worker: a worker without one has no Owner, and when it is private it takes no job.

"""

from __future__ import annotations

import inspect
from datetime import datetime, timedelta, timezone
from typing import Any

from hypothesis import given, settings, strategies as st

from server.governance.model_catalog import serves_cluster
from server.workers.pause import is_serving
from server.scheduler.queue import OWN_GPU_PREFIX, claim_eligible

_USER_IDS = st.sampled_from(
    [
        "0f6f3a52-8d1e-4b6c-9a1a-3f1f6a2b7c01",
        "0f6f3a52-8d1e-4b6c-9a1a-3f1f6a2b7c02",
        "0f6f3a52-8d1e-4b6c-9a1a-3f1f6a2b7c03",
    ]
)
_CASE = st.sampled_from([str.lower, str.upper, str.title])
_OPT_USER_ID = st.one_of(st.none(), st.just(""), _USER_IDS)
_NAMES = st.sampled_from(["llama3:8b", "qwen2.5:7b", "mistral", "auto"])
_FIT = st.sampled_from(["fits", "too_large", "unknown_vram", None])
_STATE = st.sampled_from(["approved", "pending_approval", "rejected", None])
_SHARING = st.sampled_from(["private", "shared", None])

_EXTRA = [
    name
    for name, p in inspect.signature(claim_eligible).parameters.items()
    if name
    not in {"job_model", "job_user_id", "owner_user_id", "sharing", "fit_status", "catalog_state"}
    and p.default is not inspect.Parameter.empty
]


def _norm(user_id: Any) -> str:
    return (user_id or "").strip().lower()


def _is_owner(owner: Any, requester: Any) -> bool:
    return bool(_norm(owner)) and _norm(owner) == _norm(requester)


@st.composite
def _scenario(draw):
    name = draw(_NAMES)
    own = draw(st.booleans())
    owner = draw(_OPT_USER_ID)
    requester = draw(_USER_IDS)
    if owner and draw(st.booleans()):
        requester = draw(_CASE)(owner)
    return {
        "job_model": (OWN_GPU_PREFIX + name) if own else name,
        "job_user_id": requester,
        "owner_user_id": owner,
        "sharing": draw(_SHARING),
        "fit_status": draw(_FIT),
        "catalog_state": draw(_STATE),
    }


@settings(max_examples=100, deadline=None)
@given(_scenario())
def test_matches_reference_model(args):
    own = args["job_model"].startswith(OWN_GPU_PREFIX)
    owner = _is_owner(args["owner_user_id"], args["job_user_id"])
    if args["fit_status"] != "fits":
        expected = False
    elif own:
        expected = owner
    elif args["sharing"] != "shared" and not owner:
        expected = False
    else:
        expected = args["catalog_state"] != "pending_approval"
    assert claim_eligible(**args) is expected


@settings(max_examples=100, deadline=None)
@given(_scenario())
def test_default_extra_parameters_do_not_change_result(args):
    """Any optional parameter added later (e.g. an excluded-worker set) is neutral when left at its default."""
    base = claim_eligible(**args)
    assert isinstance(base, bool)
    for name in _EXTRA:
        default = inspect.signature(claim_eligible).parameters[name].default
        assert claim_eligible(**args, **{name: default}) is base


# Property 9: Cluster eligibility is an allow-list.
# **Validates: Requirements 4.5, 7.2, 7.3, 7.6, 7.9, 7.10**
_ANY_SHARING = st.one_of(st.none(), st.sampled_from(["private", "shared", "SHARED", "public", ""]), st.text(max_size=12))
_NOW = datetime(2030, 1, 1, 12, 0, tzinfo=timezone.utc)


@settings(max_examples=100, deadline=None)
@given(
    sharing=_ANY_SHARING,
    state=st.sampled_from(["online", "offline", "draining", "revoked"]),
    pause_offset=st.one_of(st.none(), st.integers(min_value=-3600, max_value=3600)),
    authorized=st.booleans(),
    fit_status=_FIT,
    is_owner=st.booleans(),
)
def test_cluster_eligibility_is_an_allow_list(sharing, state, pause_offset, authorized, fit_status, is_owner):
    paused_until = None if pause_offset is None else _NOW + timedelta(seconds=pause_offset)
    serving = is_serving(state, paused_until, _NOW)
    assert serving is (state == "online" and (pause_offset is None or pause_offset <= 0))

    # Only the literal ``shared`` serves the cluster; None and unknown values never do.
    assert serves_cluster(sharing) is (sharing == "shared")

    owner_id = "0f6f3a52-8d1e-4b6c-9a1a-3f1f6a2b7c01"
    requester = owner_id if is_owner else "0f6f3a52-8d1e-4b6c-9a1a-3f1f6a2b7c02"
    eligible = serving and claim_eligible(
        job_model="llama3:8b",
        job_user_id=requester,
        owner_user_id=owner_id,
        sharing=sharing,
        fit_status=fit_status,
        # An unauthorized model is held in ``pending_approval``.
        catalog_state="approved" if authorized else "pending_approval",
    )
    expected = serving and fit_status == "fits" and authorized and (sharing == "shared" or is_owner)
    assert eligible is expected
    if sharing != "shared" and not is_owner:
        assert eligible is False
