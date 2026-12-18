"""Cloud models are never announced.

For any list of runtime model names, any set of names the runtime reports as remote, and any `--models` filter,
`announce` never returns a cloud model (reported remote, or a name ending in `:cloud` or `-cloud`), and returns every
other name the filter and the Allocation allow.

**Validates: Requirements 5.1, 5.2**
"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Optional

from hypothesis import given, settings, strategies as st

from worker.cli.agent import RuntimeSettings, announce, announceable

_names = st.text(alphabet="abcdefg:-._/0123456789", min_size=1, max_size=12)
_cloud = st.one_of(_names.map(lambda n: n + ":cloud"), _names.map(lambda n: n + "-cloud"))
_model_names = st.lists(st.one_of(_names, _cloud), max_size=12)


def _is_cloud(name: str, remote: frozenset[str]) -> bool:
    return name in remote or name.endswith((":cloud", "-cloud"))


class _Registry:
    def __init__(self, models: list[str], remote: frozenset[str]) -> None:
        self._adapter = SimpleNamespace(name="ollama", cloud_models=remote)
        self._models = models

    def active_runtimes(self) -> list:
        return [self._adapter]

    def models_for(self, runtime_name: str) -> list[str]:
        return list(self._models)


_SECURITY = {"runtimes": {"ollama": {"ok": True, "issues": []}}}


@settings(max_examples=100, deadline=None)
@given(
    models=_model_names,
    remote_pick=st.lists(st.integers(min_value=0, max_value=11), max_size=4),
    chosen=st.lists(st.one_of(_names, _cloud), max_size=6),
    allocation=st.one_of(st.none(), st.sets(st.one_of(_names, _cloud), max_size=8)),
)
def test_announce_never_returns_cloud_and_returns_the_rest(
    models: list[str], remote_pick: list[int], chosen: list[str], allocation: Optional[set[str]]
) -> None:
    remote = frozenset(models[i] for i in remote_pick if i < len(models))
    cfg = RuntimeSettings(models=tuple(chosen))
    result = [m["name"] for m in announce(cfg, _Registry(models, remote), _SECURITY, allocation)]

    assert not any(_is_cloud(name, remote) for name in result)
    expected = {
        n
        for n in models
        if not _is_cloud(n, remote)
        and (not chosen or n in chosen)
        and (allocation is None or n in allocation or (n.endswith(":latest") and n[: -len(":latest")] in allocation))
    }
    assert set(result) == expected
    assert len(result) == len(set(result))


@settings(max_examples=100, deadline=None)
@given(name=_names, remote=st.sets(_names, max_size=4))
def test_announceable_is_false_exactly_for_cloud_models(name: str, remote: set[str]) -> None:
    remote_set = frozenset(remote)
    assert announceable(name + ":cloud") is False
    assert announceable(name + "-cloud") is False
    assert announceable(name, remote_set) is (not _is_cloud(name, remote_set))
