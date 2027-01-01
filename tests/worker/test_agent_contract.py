"""The agent works through the Runtime_Adapter contract: GPU rules, safety state, safety events and push refusal."""
import asyncio
import json

import pytest

from cli import agent as agent_module
from cli.agent import VRAM_REPORT, Agent, RuntimeSettings
from cli.safety_settings import SafetySettings
from cli.model_push import ModelOperations, push_refusal, reference_kind
from runtimes.base import Chunk, ModelMemory, RuntimeInfo

GIB = 1024**3
TOKEN = "pld_wk_" + "x" * 20
USER = [{"role": "user", "content": "x"}]


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("PLEIADES_WORKER_HOME", str(tmp_path / "state"))
    monkeypatch.setattr(agent_module, "CONTROL_POLL_SECONDS", 0.01)
    monkeypatch.setattr(agent_module, "gpu_temperature_c", lambda: None)  # never call the real nvidia-smi


class FakeWs:
    def __init__(self):
        self.sent = []

    async def send(self, raw):
        self.sent.append(json.loads(raw))

    def of(self, kind):
        return [m for m in self.sent if m["type"] == kind]


class ContractAdapter:
    """A runtime that reports video memory through the contract. ``memory`` maps a model to (vram, offloaded) bytes."""

    name = "llamacpp"
    managed = True

    def __init__(self, loaded=None, on_load=None):
        self.memory_map = {m: ModelMemory(*v) for m, v in (loaded or {}).items()}
        self.on_load = on_load or {}
        self.loads, self.unloads, self.requests = [], [], []

    async def discover(self):
        return RuntimeInfo(self.name, "b1", True, "cuda")

    async def catalog(self):
        return []

    async def load(self, model, plan):
        self.loads.append(model)
        if model in self.on_load:
            self.memory_map[model] = ModelMemory(*self.on_load[model])

    async def unload(self, model):
        self.unloads.append(model)
        self.memory_map.pop(model, None)

    async def memory(self):
        return dict(self.memory_map)

    async def stream_chat(self, request):
        self.requests.append(request)
        yield Chunk(reasoning="hm")
        yield Chunk(content="hi", finish_reason="stop")
        yield Chunk(usage={"prompt_tokens": 2, "completion_tokens": 1})  # the usage arrives after the finish chunk

    def capabilities(self):
        return frozenset({"chat", "stream", VRAM_REPORT})


def make_agent(adapter, required=None, usable=None, model="m"):
    agent = Agent("https://s:4001", TOKEN, "box", RuntimeSettings(runtime="auto"))
    agent._registry = type("Reg", (), {"active_runtimes": lambda self: [], "resolve": lambda self, name: adapter})()
    agent._manager._adapters = {adapter.name: adapter}
    agent._announced = {model: adapter.name}
    asyncio.run(agent._manager.discover())
    if required is not None:
        agent._model_fit = {"usable_gb": usable, "models": [{"model": model, "required_gb": required}]}
    return agent


def generate(agent, adapter, ws, model="m"):
    async def scenario():
        agent._job_model["j1"] = model
        await agent._generate(ws, adapter, "j1", model, USER, {}, 5)

    asyncio.run(scenario())


def test_a_job_is_streamed_with_reasoning_apart_and_the_usage_that_follows_the_finish():
    adapter = ContractAdapter(loaded={"m": (4 * GIB, 0)})
    agent, ws = make_agent(adapter), FakeWs()
    generate(agent, adapter, ws)
    assert [m["type"] for m in ws.sent] == ["chunk", "chunk", "done"]
    assert ws.sent[0]["reasoning"] == "hm" and "delta" not in ws.sent[0]
    assert ws.sent[1]["delta"] == "hi" and "reasoning" not in ws.sent[1]
    assert ws.sent[2]["usage"] == {"prompt_tokens": 2, "completion_tokens": 1}
    assert adapter.loads == []  # it was already loaded


def test_a_new_load_is_made_through_the_adapter_and_checked_for_offload():
    adapter = ContractAdapter(on_load={"m": (3 * GIB, GIB)})  # a quarter of the model lands outside video memory
    agent, ws = make_agent(adapter), FakeWs()
    generate(agent, adapter, ws)
    assert [m["type"] for m in ws.sent] == ["error"] and ws.sent[0]["code"] == "model_offloaded"
    assert adapter.loads == ["m"] and adapter.unloads == ["m"] and adapter.requests == []
    assert agent._events == [
        {"type": "safety_event", "kind": "offloaded", "model": "m", "detail": {"runtime": "llamacpp", "offloaded_bytes": GIB}}
    ]


def test_a_model_that_does_not_fit_even_alone_fails_with_insufficient_vram_and_an_event():
    adapter = ContractAdapter()
    agent, ws = make_agent(adapter, required=12, usable=10), FakeWs()
    generate(agent, adapter, ws)
    assert ws.sent[0]["code"] == "insufficient_vram" and ws.sent[0]["retryable"] is False
    assert adapter.loads == [] and agent._events[0]["kind"] == "insufficient_vram"


def test_models_that_fit_together_stay_loaded_and_only_the_extra_one_makes_room():
    adapter = ContractAdapter(loaded={"a": (3 * GIB, 0), "b": (3 * GIB, 0)}, on_load={"m": (4 * GIB, 0)})
    agent, ws = make_agent(adapter, required=4, usable=10), FakeWs()
    generate(agent, adapter, ws)
    assert adapter.unloads == [] and ws.sent[-1]["type"] == "done"  # 3 + 3 + 4 fits in 10: nothing is unloaded


def test_safety_state_stops_new_jobs_and_events_report_it(monkeypatch):
    adapter = ContractAdapter(loaded={"m": (4 * GIB, 0)})
    agent, ws = make_agent(adapter), FakeWs()
    free = {"gb": 0.1}
    monkeypatch.setattr(agent_module, "gpu_memory_gb", lambda: (20.0, free["gb"]))

    async def scenario():
        await agent._safety_poll(ws)
        degraded = agent._safety.state
        task = asyncio.create_task(agent._control(ws))
        await asyncio.sleep(0.1)
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        free["gb"] = 8.0
        states = []
        for _ in range(3):
            await agent._safety_poll(ws)
            states.append(agent._safety.state)
        return degraded, states

    degraded, states = asyncio.run(scenario())
    assert degraded == "degraded" and states == ["cooldown", "cooldown", "ok"]
    assert {"type": "ready", "capacity": 0, "paused": False} in ws.of("ready")
    assert [e["kind"] for e in ws.of("safety_event")] == ["vram_degraded", "vram_cooldown", "vram_ok"]


def test_without_a_readable_gpu_the_worker_announces_nothing_and_reports_no_gpu(monkeypatch):
    adapter = ContractAdapter()
    agent, ws = make_agent(adapter), FakeWs()
    agent._security = {"runtimes": {}}
    monkeypatch.setattr(agent_module, "gpu_memory_gb", lambda: None)

    async def scenario():
        await agent._read_gpu()
        models = await agent._announce()
        task = asyncio.create_task(agent._control(ws))
        await asyncio.sleep(0.1)
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        return models

    assert asyncio.run(scenario()) == []
    assert [e["kind"] for e in ws.of("safety_event")] == ["no_gpu"]
    assert ws.of("ready")[-1]["capacity"] == 0


def test_an_offloaded_model_found_by_the_safety_poll_is_unloaded_and_reported(monkeypatch):
    adapter = ContractAdapter(loaded={"m": (GIB, GIB)})
    agent, ws = make_agent(adapter), FakeWs()
    monkeypatch.setattr(agent_module, "gpu_memory_gb", lambda: (20.0, 10.0))
    asyncio.run(agent._safety_poll(ws))
    assert adapter.unloads == ["m"]
    assert [(e["kind"], e["model"]) for e in ws.of("safety_event")] == [("offloaded", "m")]


def test_a_runtime_failure_reaches_the_gateway_as_a_safety_event():
    agent, ws = make_agent(ContractAdapter()), FakeWs()
    agent._runtime_failed("m", "runtime_failed")
    asyncio.run(agent._flush_events(ws))
    assert ws.sent == [{"type": "safety_event", "kind": "runtime_failed", "model": "m", "detail": {"runtime": "llamacpp"}}]


def test_hello_runtimes_are_objects_from_the_manager():
    adapter = ContractAdapter()
    agent = make_agent(adapter)
    asyncio.run(agent._manager.discover())
    assert agent._manager.hello_runtimes() == [
        {"name": "llamacpp", "version": "b1", "managed": True, "kind": "managed", "backend": "cuda", "status": "available"}
    ]


def test_owner_unloading_is_off_by_default():
    settings = RuntimeSettings.from_env({})
    assert settings.owner_unload is False
    assert agent_module.build_ollama(settings).owner_unload_enabled is False
    assert RuntimeSettings.from_env({"owner_unload": True}).owner_unload is True


# -- push refusal on the Worker ----------------------------------------------------------------
@pytest.mark.parametrize(
    ("model", "kind"),
    [("qwen3:8b", "ollama"), ("org/name", "ollama"), ("Qwen3-8B-Q4_K_M.gguf", "gguf"), ("hf.co/org/repo:Q4_K_M", "huggingface")],
)
def test_the_reference_kind_picks_the_runtimes(model, kind):
    assert reference_kind(model) == kind


def test_push_refusal_needs_a_runtime_that_can_install_the_kind():
    assert push_refusal("qwen3:8b", {"ollama"}) is None
    assert push_refusal("qwen3:8b", {"llamacpp"}) == "runtime_not_supported"
    assert push_refusal("Qwen3-8B-Q4_K_M.gguf", {"ollama"}) == "runtime_not_supported"
    assert push_refusal("Qwen3-8B-Q4_K_M.gguf", {"ollama", "llamacpp"}) is None
    assert push_refusal("qwen3:8b", set()) == "runtime_not_supported"


def test_a_push_the_installed_runtimes_cannot_perform_ends_failed_with_a_clear_code():
    sent = []

    async def send(ws, message):
        sent.append(message)

    async def scenario():
        ops = ModelOperations(
            ollama_url="http://127.0.0.1:9", send=send, pull_lock=asyncio.Lock(), is_busy=lambda m: False,
            is_allocated=lambda m: False, refusal_for=lambda m: push_refusal(m, set()),
        )
        await ops.start_push(None, {"type": "model_push", "model": "qwen3:8b"})
        for _ in range(500):  # the result also reads the inventory, which fails on the closed port
            if sent:
                break
            await asyncio.sleep(0.01)
        await ops.stop()

    asyncio.run(scenario())
    assert sent and sent[-1]["status"] == "failed" and sent[-1]["code"] == "runtime_not_supported"


def test_a_hot_gpu_degrades_the_worker_and_the_resume_margin_is_the_hysteresis(monkeypatch):
    adapter = ContractAdapter(loaded={"m": (4 * GIB, 0)})
    agent, ws = make_agent(adapter), FakeWs()
    monkeypatch.setattr(agent_module, "gpu_memory_gb", lambda: (20.0, 8.0))
    temperature = {"c": 90.0}
    monkeypatch.setattr(agent_module, "gpu_temperature_c", lambda: temperature["c"])

    async def scenario():
        states = []
        for c in (90.0, 82.0, 80.0, 80.0, 80.0):  # limit 85, margin 5: recovery needs 80 or lower
            temperature["c"] = c
            await agent._safety_poll(ws)
            states.append(agent._safety.state)
        return states

    assert asyncio.run(scenario()) == ["degraded", "degraded", "cooldown", "cooldown", "ok"]
    assert [e["kind"] for e in ws.of("safety_event")] == ["thermal_degraded", "thermal_cooldown", "thermal_ok"]
    assert ws.of("safety_event")[0]["detail"]["temperature_c"] == 90.0


def test_an_idle_worker_without_a_model_still_degrades_when_hot(monkeypatch):
    agent, ws = make_agent(ContractAdapter()), FakeWs()
    monkeypatch.setattr(agent_module, "gpu_memory_gb", lambda: (20.0, 0.1))  # free memory is not judged without a model
    monkeypatch.setattr(agent_module, "gpu_temperature_c", lambda: 95.0)
    asyncio.run(agent._safety_poll(ws))
    assert agent._safety.state == "degraded" and agent._safety.cause == "thermal"


def test_the_gateway_policy_safety_object_replaces_the_local_thresholds():
    settings = RuntimeSettings(runtime="auto", safety=SafetySettings(recovery_readings=4))
    agent = Agent("https://s:4001", TOKEN, "box", settings)
    assert agent._safety.config.recovery_readings == 4
    agent._safety = agent._safety.observe(0)  # degraded
    agent._apply_safety_policy({"recovery_readings": 2, "free_vram_safety_gb": 1, "free_vram_recovery_gb": 3,
                                "safety_poll_s": 9, "thermal_limit_c": 70, "resume_margin_c": 10})
    cfg = agent._safety.config
    assert agent._safety.state == "degraded"  # the state survives the new thresholds
    assert (cfg.safety_free_bytes, cfg.recovery_free_bytes, cfg.recovery_readings) == (GIB, 3 * GIB, 2)
    assert (cfg.thermal_limit_c, cfg.thermal_resume_c, agent._safety_settings.poll_seconds) == (70, 60, 9)
    # Each policy message is a full snapshot over the local settings; a bad one never crashes and never leaves a bad value.
    agent._apply_safety_policy("garbage")
    assert agent._safety.config.recovery_readings == 4
    agent._apply_safety_policy({"recovery_readings": "x", "free_vram_safety_gb": 5, "resume_margin_c": 3})
    assert agent._safety.config.recovery_readings == 4 and agent._safety.config.safety_free_bytes == GIB // 2
    agent._apply_safety_policy({"recovery_readings": 6})
    assert agent._safety.config.recovery_readings == 6


def test_the_gateway_poll_interval_drives_the_safety_loop():
    agent = make_agent(ContractAdapter())
    agent._apply_safety_policy({"safety_poll_s": 7})
    assert agent._safety_settings.poll_seconds == 7