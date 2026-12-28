"""Version and update decisions of the Worker_Agent auto-update (spec worker-model-push-and-panel, Requirement 11).

``version_newer`` orders versions by their numeric components and treats an unparseable version as not newer.
``update_state`` and ``update_allowed`` decide the Update_State and whether an update may start. The Gateway
(``server.workers.agent_update``) and the agent (``cli.auto_update``) each hold a copy of the rule, because the
worker bundle does not import ``server/``; the last property says both copies agree.

**Validates: Requirements 11.14, 11.15, 11.16**
"""

from __future__ import annotations

from hypothesis import given, settings, strategies as st

from cli import auto_update as worker
from server.workers import agent_update as gateway

_SETTINGS = settings(max_examples=200, deadline=None)

_components = st.lists(st.integers(min_value=0, max_value=10**6), min_size=1, max_size=4)


def _text(parts: list[int]) -> str:
    return ".".join(str(p) for p in parts)


versions = _components.map(_text)
# Text that is not a version: letters, suffixes, a prefix, a non-ASCII digit, empty, five components, spaces inside.
junk = st.one_of(
    st.text(max_size=12).filter(lambda s: gateway.parse_version(s) is None),
    versions.map(lambda v: v + "-rc1"),
    versions.map(lambda v: "v" + v),
    versions.map(lambda v: v + ".0.0.0.0.1"),
    st.sampled_from(["", " ", "1..2", "1.", ".1", "\u0661.\u0662", "1.2.x", "latest"]),
)
fleet = st.booleans()
attempt_states = st.sampled_from(["updating", "current", "failed", "rolled_back"])


def _pad(parts: list[int], zeros: int) -> list[int]:
    return parts + [0] * zeros


@_SETTINGS
@given(a=_components, b=_components)
def test_newer_follows_the_numeric_components(a, b):
    """Components are compared as numbers, a missing trailing component is zero."""
    size = max(len(a), len(b))
    expected = _pad(a, size - len(a)) > _pad(b, size - len(b))
    assert gateway.version_newer(_text(a), _text(b)) is expected


@_SETTINGS
@given(parts=_components, zeros=st.integers(0, 3))
def test_trailing_zero_components_do_not_change_the_version(parts, zeros):
    padded = _text(_pad(parts, zeros)) if len(parts) + zeros <= 4 else _text(parts)
    assert not gateway.version_newer(padded, _text(parts))
    assert not gateway.version_newer(_text(parts), padded)


@_SETTINGS
@given(a=versions, b=versions, c=versions)
def test_newer_is_a_strict_order(a, b, c):
    assert not gateway.version_newer(a, a)
    if gateway.version_newer(a, b):
        assert not gateway.version_newer(b, a)
        if gateway.version_newer(b, c):
            assert gateway.version_newer(a, c)


@_SETTINGS
@given(good=versions, bad=junk)
def test_an_unparseable_version_is_never_newer_and_nothing_is_newer_than_it(good, bad):
    assert not gateway.version_newer(bad, good)
    assert not gateway.version_newer(good, bad)
    assert not gateway.version_newer(bad, bad)


@_SETTINGS
@given(value=st.one_of(st.none(), st.integers(), st.floats(), st.lists(st.integers())), good=versions)
def test_a_value_that_is_not_text_is_never_newer(value, good):
    assert not gateway.version_newer(value, good)
    assert not gateway.version_newer(good, value)


@_SETTINGS
@given(agent=st.one_of(versions, junk, st.none()), manifest=st.one_of(versions, junk, st.none()), enabled=fleet,
       state=st.one_of(st.none(), attempt_states), target=st.one_of(versions, junk, st.none()))
def test_the_update_state_follows_the_versions_the_setting_and_the_last_attempt(agent, manifest, enabled, state, target):
    reported = None if state is None else gateway.ReportedUpdate(state, target)
    result = gateway.update_state(agent, manifest, enabled, reported)
    assert result in gateway.UPDATE_STATES
    outdated = gateway.version_newer(manifest, agent)
    assert gateway.is_outdated(agent, manifest) is outdated
    if not outdated:
        assert result == gateway.CURRENT  # not older than the manifest, whatever the attempt or the setting
        return
    assert result != gateway.CURRENT
    if reported is None or reported.state not in ("updating", "failed", "rolled_back"):
        assert result == (gateway.OUTDATED if enabled else gateway.DISABLED)
    elif gateway.parse_version(target) is not None and gateway.parse_version(target) >= gateway.parse_version(manifest):
        assert result == reported.state  # the attempt aimed at this manifest version or above decides
    else:
        assert result == (gateway.OUTDATED if enabled else gateway.DISABLED)  # an attempt at an older target is history


@_SETTINGS
@given(agent=versions, manifest=versions, enabled=fleet)
def test_a_failed_attempt_blocks_a_version_until_the_manifest_names_a_higher_one(agent, manifest, enabled):
    if not gateway.version_newer(manifest, agent):
        return
    failed = gateway.ReportedUpdate("failed", manifest)
    assert gateway.update_state(agent, manifest, enabled, failed) == "failed"
    parts = list(gateway.parse_version(manifest))
    parts[-1] += 1
    higher = _text(parts)
    assert gateway.version_newer(higher, manifest)
    assert gateway.update_state(agent, higher, enabled, failed) == (gateway.OUTDATED if enabled else gateway.DISABLED)


@_SETTINGS
@given(agent=st.one_of(versions, junk), manifest=st.one_of(versions, junk, st.none()), enabled=fleet,
       attempted=st.one_of(st.none(), versions, junk))
def test_an_update_is_allowed_only_when_enabled_newer_and_not_tried(agent, manifest, enabled, attempted):
    allowed = gateway.update_allowed(agent, manifest, enabled, attempted)
    if allowed:
        assert enabled and gateway.version_newer(manifest, agent)
        if gateway.parse_version(attempted) is not None:
            assert gateway.version_newer(manifest, attempted)
    if enabled and gateway.version_newer(manifest, agent) and gateway.parse_version(attempted) is None:
        assert allowed
    if manifest is not None and gateway.parse_version(manifest) is not None:
        assert not gateway.update_allowed(agent, manifest, enabled, manifest)  # one attempt per version


@_SETTINGS
@given(agent=st.one_of(versions, junk), manifest=st.one_of(versions, junk, st.none()), enabled=fleet,
       attempted=st.one_of(st.none(), versions, junk), other=st.one_of(versions, junk, st.none()))
def test_the_gateway_and_the_agent_decide_alike(agent, manifest, enabled, attempted, other):
    assert gateway.version_newer(manifest, agent) == worker.version_newer(manifest, agent)
    assert gateway.version_newer(other, manifest) == worker.version_newer(other, manifest)
    assert gateway.parse_version(agent) == worker.parse_version(agent)
    assert gateway.update_allowed(agent, manifest, enabled, attempted) == worker.update_allowed(agent, manifest, enabled, attempted)
