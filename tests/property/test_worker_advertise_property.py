"""The worker announces only what is safe.

For any security result per runtime, mode (strict or warn_only) and policy availability: in strict mode the
announced models are exactly those of the approved runtimes, in warn_only mode all of them are announced (the
runtime report with its issues goes in the heartbeat), and without a policy no job is accepted.

"""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

from hypothesis import given, settings, strategies as st

from worker.cli.agent import Agent, RuntimeSettings, announce

RUNTIMES = ("ollama", "vllm")
_names = st.text(alphabet="abcdefgh-._/0123456789", min_size=1, max_size=10)
_report = st.fixed_dictionaries(
    {"ok": st.booleans(), "issues": st.lists(st.text(alphabet="abc ", min_size=1, max_size=8), max_size=3)}
)


class _Registry:
    def __init__(self, models: dict[str, list[str]]) -> None:
        self._adapters = [SimpleNamespace(name=n) for n in RUNTIMES]
        self._models = models

    def active_runtimes(self) -> list:
        return self._adapters

    def models_for(self, runtime_name: str) -> list[str]:
        return list(self._models[runtime_name])


class _Ws:
    def __init__(self) -> None:
        self.sent: list[dict] = []

    async def send(self, raw: str) -> None:
        self.sent.append(json.loads(raw))


@settings(max_examples=100, deadline=None)
@given(
    models=st.fixed_dictionaries({r: st.lists(_names, max_size=6, unique=True) for r in RUNTIMES}),
    reports=st.fixed_dictionaries({r: _report for r in RUNTIMES}),
    mode=st.sampled_from(["strict", "warn_only"]),
)
def test_announced_models_follow_the_mode_and_the_security_result(models, reports, mode) -> None:
    security = {"runtimes": reports}
    result = announce(RuntimeSettings(mode=mode), _Registry(models), security)

    announced = {(m["runtime"], m["name"]) for m in result}
    everything = {(r, n) for r in RUNTIMES for n in models[r]}
    approved = {(r, n) for r, n in everything if reports[r]["ok"]}
    # A model name listed by two runtimes is announced once, by the first runtime that lists it.
    by_name = {}
    for runtime, name in sorted(everything, key=lambda p: RUNTIMES.index(p[0])):
        by_name.setdefault(name, runtime)
    allowed = approved if mode == "strict" else everything

    assert {n for _, n in announced} == {n for _, n in allowed}
    assert len(result) == len({m["name"] for m in result})
    if mode == "strict":
        assert all(reports[r]["ok"] for r, _ in announced)
    else:
        assert {n for _, n in announced} == set(by_name)


@settings(max_examples=100, deadline=None)
@given(model=_names, with_policy=st.booleans(), state=st.sampled_from(["available", "unavailable"]))
def test_no_job_is_accepted_without_the_policy(model: str, with_policy: bool, state: str) -> None:
    agent = Agent("https://s:4001", "pld_wk_" + "x" * 20, "box", RuntimeSettings())
    agent._announced = {model: "ollama"}
    if with_policy:
        agent.policy = {model: {"model": model, "state": state}}
    ws = _Ws()

    asyncio.run(agent._assign(ws, {"job_id": "j1", "model": model, "messages": [], "params": {}}))

    if not with_policy:
        assert [m["type"] for m in ws.sent] == ["error"] and ws.sent[0]["code"] == "no_policy"
        assert not agent._jobs
    elif state != "available":
        assert ws.sent[0]["code"] == "model_not_available" and not agent._jobs
