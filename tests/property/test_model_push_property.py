"""Model push: pure rules of the Push_Preflight, the operation state machine and the Allocation replacement.

Properties 1 to 8 of the design of ``worker-model-push-and-panel``. Each runs at least 100 examples.
"""
from __future__ import annotations

import string
from dataclasses import replace

from hypothesis import given, settings, strategies as st

from server.governance.allocation import ACTIVE, ADMIN, OWNER, PENDING_OWNER, Allocation
from server.governance.fit import FITS, TOO_LARGE, UNKNOWN_VRAM
from server.workers.model_push import (
    MAX_RESENDS,
    RECONNECT_WINDOW_SECONDS,
    STALL_SECONDS,
    TERMINAL_STATES,
    TIMEOUT_SECONDS,
    Accepted,
    DiskVerdict,
    OverrideRequired,
    PushEvent,
    Refused,
    accept_pending,
    disk_verdict,
    fit_status,
    is_cloud_reference,
    next_operation_state,
    parse_model_reference,
    push_preflight_verdict,
    replace_allocation,
)
from server.workers.model_registry import OverheadConfig, RegistryMetadata, VramEstimate, estimate_vram

EXAMPLES = settings(max_examples=200, deadline=None)

LOWER = set(string.ascii_lowercase + string.digits)
SEGMENT_CHARS = LOWER | set("._-")
TAG_CHARS = set(string.ascii_letters + string.digits) | set("._-")

# --- Property 1 and 2 -----------------------------------------------------------------------

segment = st.text(alphabet=sorted(SEGMENT_CHARS), min_size=1, max_size=20)
tag = st.text(alphabet=sorted(TAG_CHARS), min_size=1, max_size=12)
valid_reference = st.builds(
    lambda ns, name, t: (f"{ns}/" if ns else "") + name + (f":{t}" if t else ""),
    st.one_of(st.none(), segment),
    segment,
    st.one_of(st.none(), tag),
).filter(lambda s: ".." not in s)
noisy_text = st.text(alphabet=list("abcZ09:/._-@ \n\t\u00e9\u0661") , max_size=40)
mutated_reference = st.one_of(
    valid_reference.map(lambda s: s + "@sha256:abc"),
    valid_reference.map(lambda s: "https://" + s),
    valid_reference.map(lambda s: " " + s),
    valid_reference.map(lambda s: s.replace("/", "//", 1)),
    valid_reference.map(lambda s: s + ":"),
    valid_reference.map(lambda s: "-" + s),
    valid_reference.map(lambda s: s + "x" * 200),
    valid_reference.map(lambda s: s.upper() + "/Q"),
)


def reference_oracle(s: str) -> bool:
    """Written from the Reference_Format text, independent of the regular expression in the code."""
    if not s or len(s) > 200 or ".." in s or "@" in s or any(c.isspace() for c in s):
        return False
    if s.count(":") > 1:
        return False
    path, colon, tag_part = s.partition(":")
    if colon and not tag_part:
        return False
    parts = path.split("/")
    if len(parts) not in (1, 2):
        return False
    for part in parts:
        if not part or part[0] not in LOWER or any(c not in SEGMENT_CHARS for c in part):
            return False
    if colon and (tag_part[0] not in TAG_CHARS - set("._-") or any(c not in TAG_CHARS for c in tag_part)):
        return False
    return True


@EXAMPLES
@given(st.one_of(valid_reference, mutated_reference, noisy_text))
def test_property_1_reference_format_acceptance(raw):
    """**Property 1: Reference_Format acceptance**

    **Validates: Requirements 2.4, 3.20, 5.2**
    """
    parsed = parse_model_reference(raw)
    assert (parsed is not None) == reference_oracle(raw)
    if parsed is not None:
        assert parsed.raw == raw and parsed.name


@given(st.one_of(st.integers(), st.none(), st.binary(), st.lists(st.text())))
def test_property_1_non_strings_are_refused(value):
    assert parse_model_reference(value) is None


def random_case(s: str, flips: list[bool]) -> str:
    return "".join(c.upper() if flips[i % len(flips)] else c for i, c in enumerate(s))


@EXAMPLES
@given(
    valid_reference,
    st.sampled_from([":cloud", "-cloud", ":Cloud", "-CLOUD", "-cloud:", ":clouds", "cloud", ":cloud:7b", "-clou"]),
    st.lists(st.booleans(), min_size=1, max_size=5),
    st.booleans(),
)
def test_property_2_cloud_reference_detection(base, suffix, flips, flip_case):
    """**Property 2: Cloud reference detection**

    **Validates: Requirements 3.15**
    """
    name = base + suffix
    if flip_case:
        name = random_case(name, flips)
    expected = name.lower().endswith((":cloud", "-cloud"))
    assert is_cloud_reference(name) is expected
    parsed = parse_model_reference(name)
    if parsed is not None:
        assert is_cloud_reference(parsed) is expected


# --- Property 3 -----------------------------------------------------------------------------

layers = st.lists(st.integers(min_value=1, max_value=60 * 1024**3), min_size=1, max_size=4).map(tuple)
quant = st.sampled_from(["Q4_K_M", "Q8_0", "F16", "Q2_K", "WEIRD_QUANT"])
params = st.floats(min_value=0.05, max_value=700, allow_nan=False, allow_infinity=False)
overhead = st.builds(
    OverheadConfig,
    context_tokens=st.integers(min_value=1, max_value=131072),
    kv_gib_per_billion_params=st.floats(min_value=0, max_value=1, allow_nan=False),
    fixed_gib=st.floats(min_value=0, max_value=8, allow_nan=False),
)
metadata = st.builds(
    RegistryMetadata,
    st.just("m:1"),
    layers,
    st.none(),
    params,
    quant,
)


@EXAMPLES
@given(metadata, overhead, params)
def test_property_3_estimate_is_deterministic_and_monotonic_in_parameter_size(meta, over, other_params):
    """**Property 3: VRAM estimate determinism and monotonicity**

    **Validates: Requirements 10.2, 10.9, 10.12**
    """
    first = estimate_vram(meta, over)
    assert first is not None and first == estimate_vram(meta, over) and first.source == "registry"
    low, high = sorted((meta.parameter_billions, other_params))
    small = estimate_vram(replace(meta, parameter_billions=low), over)
    large = estimate_vram(replace(meta, parameter_billions=high), over)
    assert small.gb <= large.gb


@EXAMPLES
@given(
    metadata,
    overhead,
    st.sampled_from(["layers_empty", "layers_zero", "params_none", "params_zero", "params_nan", "quant_none", "quant_blank"]),
)
def test_property_3_a_missing_required_field_gives_no_estimate(meta, over, missing):
    bad = {
        "layers_empty": replace(meta, layer_bytes=()),
        "layers_zero": replace(meta, layer_bytes=(0, 0)),
        "params_none": replace(meta, parameter_billions=None),
        "params_zero": replace(meta, parameter_billions=0.0),
        "params_nan": replace(meta, parameter_billions=float("nan")),
        "quant_none": replace(meta, quantization=None),
        "quant_blank": replace(meta, quantization="  "),
    }[missing]
    assert estimate_vram(bad, over) is None


# --- Property 4 and 5 -----------------------------------------------------------------------

estimates = st.one_of(
    st.none(),
    st.builds(VramEstimate, st.floats(min_value=0, max_value=500, allow_nan=False), st.sampled_from(["profile", "registry", "measured", "unknown"])),
)


@EXAMPLES
@given(estimates, st.floats(min_value=0, max_value=500, allow_nan=False), st.booleans())
def test_property_4_fit_status_classification(estimate, usable, has_gpu):
    """**Property 4: Fit status classification**

    **Validates: Requirements 3.3, 3.5, 3.6, 3.7**
    """
    status = fit_status(estimate, usable, has_gpu)
    known = estimate is not None and estimate.source != "unknown"
    if not has_gpu or (known and estimate.gb > usable):
        assert status == TOO_LARGE
    elif not known:
        assert status == UNKNOWN_VRAM
    else:
        assert status == FITS


sizes = st.integers(min_value=0, max_value=10**13)


@EXAMPLES
@given(sizes, sizes, sizes)
def test_property_5_disk_verdict(download, free, reserve):
    """**Property 5: Disk verdict**

    **Validates: Requirements 3.12, 3.13**
    """
    verdict = disk_verdict(download, free, reserve)
    assert (verdict.status == "insufficient") == (download + reserve > free)
    assert (verdict.download_bytes, verdict.disk_free_bytes, verdict.reserve_bytes) == (download, free, reserve)


# --- Property 6 -----------------------------------------------------------------------------

CATALOG_STATES = [None, "available", "pending_approval", "local_only", "blocked", "unavailable"]
references = st.one_of(valid_reference, valid_reference.map(lambda s: s + ":cloud"), noisy_text)
disks = st.one_of(st.none(), st.builds(disk_verdict, sizes, sizes, sizes))
warning_codes = st.sets(st.sampled_from(["too_large", "no_gpu", "unknown_vram", "other"])).map(frozenset)


@EXAMPLES
@given(
    references,
    st.sampled_from(CATALOG_STATES),
    st.sampled_from([FITS, TOO_LARGE, UNKNOWN_VRAM]),
    disks,
    warning_codes,
    st.booleans(),
    st.booleans(),
)
def test_property_6_push_preflight_verdict_composition(ref, state, fit, disk, overrides, has_gpu, downloadable):
    """**Property 6: Push_Preflight verdict composition**

    **Validates: Requirements 2.4, 2.6, 3.8, 3.12, 3.15, 3.17**
    """
    verdict = push_preflight_verdict(ref, state, fit, disk, overrides, has_gpu=has_gpu, downloadable=downloadable)
    if not reference_oracle(ref):
        assert verdict == Refused("invalid_model_reference")
    elif ref.lower().endswith((":cloud", "-cloud")) or not downloadable:
        assert verdict == Refused("cloud_model")
    elif state in ("blocked", "unavailable"):
        assert verdict == Refused("model_not_allowed")
    elif disk is None:
        assert verdict == Refused("disk_unknown")
    elif disk.status == "insufficient":
        assert verdict == Refused("insufficient_disk")
    else:
        if not has_gpu:
            needed = {"no_gpu"}
        elif fit == TOO_LARGE:
            needed = {"too_large"}
        elif fit == UNKNOWN_VRAM:
            needed = {"unknown_vram"}
        else:
            needed = set()
        if needed - overrides:
            assert isinstance(verdict, OverrideRequired)
            assert set(verdict.warnings) == needed - overrides
        else:
            assert isinstance(verdict, Accepted) and set(verdict.warnings) == needed


# --- Property 7 -----------------------------------------------------------------------------

events = st.builds(
    PushEvent,
    st.sampled_from(["progress", "idle", "tick", "disconnect", "reconnect", "sweep", "cancel", "completed", "failed", "restart"]),
    st.one_of(st.none(), st.just("disk_full")),
)
elapsed_values = st.one_of(
    st.floats(min_value=0, max_value=30000, allow_nan=False),
    st.sampled_from([0, STALL_SECONDS - 1, STALL_SECONDS, RECONNECT_WINDOW_SECONDS, RECONNECT_WINDOW_SECONDS + 1, TIMEOUT_SECONDS - 1, TIMEOUT_SECONDS]),
)
START_STATES = ["requested", "downloading", "interrupted", "completed", "failed", "cancelled", "preflight_refused"]


@EXAMPLES
@given(st.sampled_from(START_STATES), st.lists(st.tuples(events, elapsed_values), max_size=25))
def test_property_7_operation_state_transitions(start, steps):
    """**Property 7: Operation state transitions**

    **Validates: Requirements 4.3, 4.4, 4.5, 4.6, 4.7, 4.9, 4.10**
    """
    state, retries = start, 0
    for event, elapsed in steps:
        before = state
        out = next_operation_state(state, event, elapsed, retries)
        if before in TERMINAL_STATES:
            assert out.state == before and not out.resend
        if out.state == "interrupted" and before != "interrupted":
            assert before in ("requested", "downloading")
        if out.state == "failed" and before not in TERMINAL_STATES:
            assert out.code
        if out.resend:
            assert before == "interrupted" and out.state == "requested"
            assert elapsed <= RECONNECT_WINDOW_SECONDS and retries < MAX_RESENDS
            assert out.retries == retries + 1
        else:
            assert out.retries == retries
        assert out.retries <= MAX_RESENDS
        if event.kind == "cancel" and before not in TERMINAL_STATES:
            assert out.state == "cancelled"
        if event.kind == "completed" and before in ("requested", "downloading"):
            assert out.state == "completed"
        if event.kind == "idle" and before in ("requested", "downloading"):
            assert out.state == ("failed" if elapsed >= STALL_SECONDS else before)
            assert (out.code == "stalled") == (out.state == "failed")
        if event.kind == "tick" and before in ("requested", "downloading"):
            assert out.state == ("failed" if elapsed >= TIMEOUT_SECONDS else before)
        if event.kind in ("disconnect", "restart") and before in ("requested", "downloading"):
            assert out.state == "interrupted"
        if event.kind == "reconnect" and before == "interrupted" and (
            elapsed > RECONNECT_WINDOW_SECONDS or retries >= MAX_RESENDS
        ):
            assert out.state == "failed" and out.code == "worker_lost"
        if event.kind == "sweep" and before == "interrupted":
            assert out.state == ("failed" if elapsed > RECONNECT_WINDOW_SECONDS else "interrupted")
        state, retries = out.state, out.retries


# --- Property 8 -----------------------------------------------------------------------------

model_names = st.text(alphabet=list("abcdef:.-0123"), min_size=1, max_size=8)
rows = st.lists(
    st.builds(Allocation, st.just("w1"), model_names, st.sampled_from(["admin", "owner-user"]), st.sampled_from([ACTIVE, PENDING_OWNER])),
    max_size=8,
    unique_by=lambda a: a.model,
).map(tuple)
requested_sets = st.sets(model_names, max_size=8)


@EXAMPLES
@given(rows, requested_sets)
def test_property_8_admin_allocation_replaces_everything(current, requested):
    """**Property 8: Admin_Allocation replacement on a worker with an Owner**

    **Validates: Requirements 6.7, 6.8, 6.9, 6.10, 6.11**
    """
    result = replace_allocation(current, requested, ADMIN, worker_id="w1", requested_by="admin")
    assert {a.model for a in result} == requested and len(result) == len(requested)
    assert all(a.state == ACTIVE and a.worker_id == "w1" for a in result)
    assert not [a for a in result if a.state == PENDING_OWNER]
    # an Owner's accept finds nothing waiting and changes nothing
    assert accept_pending(result) == result


@EXAMPLES
@given(rows, requested_sets)
def test_property_8_owner_allocation_keeps_the_existing_semantics(current, requested):
    """The Owner's own call stays as in ``worker-model-management``: active at once, replaces the previous one."""
    result = replace_allocation(current, requested, OWNER, worker_id="w1", requested_by="owner-user")
    assert {a.model for a in result} == requested
    assert all(a.state == ACTIVE and a.requested_by == "owner-user" for a in result)


@EXAMPLES
@given(rows)
def test_property_8_accept_pending(current):
    result = accept_pending(current)
    assert [a.model for a in result] == [a.model for a in current]
    assert all(a.state == ACTIVE for a in result if any(c.model == a.model and c.state == PENDING_OWNER for c in current))
    if not any(a.state == PENDING_OWNER for a in current):
        assert result == current
    assert not [a for a in result if a.state == PENDING_OWNER]
