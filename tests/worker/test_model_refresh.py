"""The worker re-announces its models when the runtime list changes."""
import asyncio

from cli.agent import Agent, RuntimeSettings


class _Adapter:
    name = "ollama"


class _Registry:
    def __init__(self, models):
        self.models = list(models)
        self.refreshed = 0

    def refresh(self):
        self.refreshed += 1

    def active_runtimes(self):
        return [_Adapter()]

    def models_for(self, runtime):
        return list(self.models)


class _Ws:
    def __init__(self):
        self.sent = []


def _agent(registry):
    agent = Agent("https://s:4001", "pld_wk_test", "box", RuntimeSettings(mode="warn_only"))
    agent._registry = registry
    agent._security = {"runtimes": {"ollama": {"ok": True}}}
    agent._announced = {m: "ollama" for m in registry.models}
    sent = []

    async def _send(ws, message):
        sent.append(message)

    agent._send = _send
    agent._status = lambda connected: None
    return agent, sent


def test_no_message_when_models_unchanged():
    registry = _Registry(["a"])
    agent, sent = _agent(registry)
    asyncio.run(agent._refresh_models(_Ws()))
    assert registry.refreshed == 1 and sent == []


def test_removed_and_added_models_are_reannounced():
    registry = _Registry(["old"])
    agent, sent = _agent(registry)
    registry.models = ["new"]  # e.g. `ollama rm old` and `ollama pull new`
    asyncio.run(agent._refresh_models(_Ws()))
    assert [m["name"] for m in sent[-1]["models"]] == ["new"]
    assert set(agent._announced) == {"new"}
