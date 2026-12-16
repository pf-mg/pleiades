"""Cloud models are never announced.

For any list of runtime model names and any `--models` filter, `announce` never returns a name ending in
`:cloud`, and returns every other name the filter and the Allocation allow.

"""

from __future__ import annotations

from types import SimpleNamespace
from typing import Optional

from hypothesis import given, settings, strategies as st

from worker.cli.agent import RuntimeSettings, announce, announceable

_names = st.text(alphabet="abcdefg:-._/0123456789", min_size=1, max_size=12)
_cloud = _names.map(lambda n: n + ":cloud")
_model_names = st.lists(st.one_of(_names, _cloud), max_size=12)


class _Registry:
    def __init__(self, models: list[str]) -> None:
        self._adapter = SimpleNamespace(name="ollama")
        self._models = models

    def active_runtimes(self) -> list:
        return [self._adapter]

    def models_for(self, runtime_name: str) -> list[str]:
        return list(self._models)


_SECURITY = {"runtimes": {"ollama": {"ok": True, "issues": []}}}


@settings(max_examples=100, deadline=None)
@given(
    models=_model_names,
    chosen=st.lists(st.one_of(_names, _cloud), max_size=6),
    allocation=st.one_of(st.none(), st.sets(st.one_of(_names, _cloud), max_size=8)),
)
def test_announce_never_returns_cloud_and_returns_the_rest(
    models: list[str], chosen: list[str], allocation: Optional[set[str]]
) -> None:
    cfg = RuntimeSettings(models=tuple(chosen))
    result = [m["name"] for m in announce(cfg, _Registry(models), _SECURITY, allocation)]

    assert not any(name.endswith(":cloud") for name in result)
    expected = {
        n
        for n in models
        if not n.endswith(":cloud")
        and (not chosen or n in chosen)
        and (allocation is None or n in allocation or (n.endswith(":latest") and n[: -len(":latest")] in allocation))
    }
    assert set(result) == expected
    assert len(result) == len(set(result))


@settings(max_examples=100, deadline=None)
@given(name=_names)
def test_announceable_is_false_exactly_for_cloud_suffix(name: str) -> None:
    assert announceable(name + ":cloud") is False
    assert announceable(name) is (not name.endswith(":cloud"))
