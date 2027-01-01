"""llama.cpp model management: the push of a Hugging Face GGUF model, removal, the allocation pull, the load plan and the
benchmark, all through the runtime contract. The network is a fake file server; nothing is downloaded for real."""
import asyncio
import json
import sys
from pathlib import Path

import pytest

from cli import agent as agent_module
from cli.agent import Agent, RuntimeSettings, build_registry
from cli.benchmark import run_benchmark
from cli.model_push import INSTALL_CAPABILITY, ModelOperations, push_refusal, reference_matches
from runtimes.base import Chunk, RuntimeStreamError
from runtimes.llamacpp import LlamaCppAdapter
from runtimes.model_fetch import HfArtifact, ModelFetcher

sys.path.insert(0, str(Path(__file__).parent))
from test_model_fetch import DATA, REFERENCE, REV, SHA, FakeHf, write_gguf  # noqa: E402

WIRE = {"owner": "acme", "repo": "tiny-gguf", "revision": REV, "file": "tiny-Q4_K_M.gguf", "sha256": SHA, "size": len(DATA)}
OK = {"runtimes": {"ollama": {"ok": True, "issues": []}, "llamacpp": {"ok": True, "issues": []}}}


class Socket:
    def __init__(self):
        self.sent = []

    async def send(self, text):
        self.sent.append(json.loads(text))

    def of(self, kind):
        return [m for m in self.sent if m["type"] == kind]


def make_adapter(tmp_path, fake=None):
    fake = fake or FakeHf()
    fetcher = ModelFetcher(tmp_path / "llamacpp" / "models", client=fake.client, disk_free=lambda _f: 10**12, disk_floor_bytes=0)
    return LlamaCppAdapter(tmp_path / "llamacpp", fetcher=fetcher), fake


def make_ops(adapter, sent, **kw):
    async def send(_ws, message):
        sent.append(message)

    values = dict(
        ollama_url="http://127.0.0.1:9", send=send, pull_lock=asyncio.Lock(), is_busy=lambda m: False,
        is_allocated=lambda m: False, llama=lambda: adapter, progress_interval=0.01,
    )
    return ModelOperations(**{**values, **kw})


async def push(ops, message):
    await ops.start_push(None, message)
    task = ops._push[1]
    await task


# --- push and removal -------------------------------------------------------------------------


def test_llamacpp_can_install_models_so_the_push_refusal_is_lifted(tmp_path):
    adapter, _ = make_adapter(tmp_path)
    assert INSTALL_CAPABILITY in adapter.capabilities()
    assert push_refusal(REFERENCE, {"ollama"}) == "runtime_not_supported"
    assert push_refusal(REFERENCE, {"ollama", adapter.name}) is None


def test_a_push_downloads_verifies_and_reports_the_installed_model(tmp_path):
    adapter, fake = make_adapter(tmp_path)
    sent = []
    ops = make_ops(adapter, sent)
    asyncio.run(push(ops, {"type": "model_push", "model": REFERENCE, "artifact": WIRE}))
    progress = [m for m in sent if m["type"] == "model_push_progress"]
    result = [m for m in sent if m["type"] == "model_push_result"][-1]
    assert progress and progress[-1]["bytes_done"] == progress[-1]["bytes_total"] == len(DATA)
    assert result["status"] == "completed" and result["size_bytes"] == len(DATA)
    assert {"name": REFERENCE, "size_bytes": len(DATA)} in result["installed"]
    assert adapter.is_installed(REFERENCE, WIRE) and adapter.installed() == [(REFERENCE, len(DATA))]
    # The same push again downloads nothing.
    before = len(fake.requests)
    asyncio.run(push(ops, {"type": "model_push", "model": REFERENCE, "artifact": WIRE}))
    assert len(fake.requests) == before


@pytest.mark.parametrize(
    ("message", "code"),
    [
        ({"model": REFERENCE}, "artifact_required"),
        ({"model": REFERENCE, "artifact": {**WIRE, "sha256": "0" * 64}}, "hash_mismatch"),
        ({"model": "hf.co/other/repo:Q4", "artifact": WIRE}, "invalid_model_reference"),
        ({"model": REFERENCE, "artifact": {**WIRE, "revision": "main"}}, "invalid_artifact"),
    ],
)
def test_a_push_the_gateway_did_not_describe_or_the_file_does_not_match_fails(tmp_path, message, code):
    adapter, _ = make_adapter(tmp_path)
    sent = []
    asyncio.run(push(make_ops(adapter, sent), {"type": "model_push", **message}))
    result = [m for m in sent if m["type"] == "model_push_result"][-1]
    assert (result["status"], result["code"]) == ("failed", code)
    assert adapter.installed() == []


def test_a_push_without_llamacpp_is_not_supported(tmp_path):
    sent = []
    ops = make_ops(None, sent, llama=lambda: None)
    asyncio.run(push(ops, {"type": "model_push", "model": REFERENCE, "artifact": WIRE}))
    assert [m for m in sent if m["type"] == "model_push_result"][-1]["code"] == "runtime_not_supported"


def test_removal_deletes_the_files_unless_the_model_is_allocated_or_busy(tmp_path):
    adapter, _ = make_adapter(tmp_path)
    sent = []
    asyncio.run(push(make_ops(adapter, sent), {"type": "model_push", "model": REFERENCE, "artifact": WIRE}))

    async def remove(**kw):
        ops = make_ops(adapter, sent, **kw)
        await ops._run_remove(None, {"model": REFERENCE})
        return [m for m in sent if m["type"] == "model_remove_result"][-1]

    assert asyncio.run(remove(is_allocated=lambda m: True))["code"] == "model_allocated"
    assert asyncio.run(remove(is_busy=lambda m: True))["code"] == "model_busy"
    assert adapter.installed() != []
    done = asyncio.run(remove())
    assert done["status"] == "completed" and done["installed"] == []
    assert adapter.installed() == [] and not list(adapter.models_dir.iterdir())


def test_the_reference_must_name_the_repository_of_its_artifact():
    art = HfArtifact.from_wire(WIRE)
    assert reference_matches("hf.co/Acme/Tiny-GGUF:Q4", art)
    assert not reference_matches("hf.co/acme/other:Q4", art)


# --- the adapter --------------------------------------------------------------------------------


def test_an_installed_model_is_in_the_catalog_before_it_is_loaded_and_needs_a_plan_to_load(tmp_path):
    adapter, _ = make_adapter(tmp_path)
    asyncio.run(adapter.install_model(REFERENCE, artifact=WIRE))
    entries = asyncio.run(adapter.catalog())
    assert [(e.name, e.installed, e.loaded, e.size_bytes) for e in entries] == [(REFERENCE, True, False, len(DATA))]
    with pytest.raises(RuntimeStreamError) as caught:
        asyncio.run(adapter.load(REFERENCE, None))
    assert caught.value.code == "runtime_model_not_planned"
    assert adapter.model_path(REFERENCE, WIRE) == str(HfArtifact.from_wire(WIRE).path(adapter.models_dir))


# --- the agent: allocation pull and load plan -----------------------------------------------------


@pytest.fixture(autouse=True)
def isolated_agent(tmp_path, monkeypatch):
    monkeypatch.setenv("PLEIADES_WORKER_HOME", str(tmp_path / "state"))
    monkeypatch.setattr(agent_module, "server_proxy_url", lambda url: None)


def make_agent(adapter=None, **settings):
    values = {"ollama_url": "http://127.0.0.1:9", "vllm_url": "http://127.0.0.1:9", "runtime": "auto", **settings}
    agent = Agent("http://127.0.0.1:1", "token", "w", RuntimeSettings(**values))
    agent._registry = build_registry(agent.settings, agent._vllm_adapter)
    agent._security = OK
    agent._status = lambda connected: None
    if adapter is not None:
        agent._llamacpp = adapter
        agent._manager = type("M", (), {"adapter": lambda s, n: adapter if n == adapter.name else None, "active": lambda s: [adapter]})()
    return agent


def test_an_allocation_downloads_the_model_builds_the_plan_and_announces_the_context(tmp_path):
    adapter, _ = make_adapter(tmp_path)
    agent = make_agent(adapter)
    agent._context_ceiling, agent._min_context = 4096, 1024
    agent._allocation = {REFERENCE}
    agent._allocation_artifacts = {REFERENCE: WIRE}
    agent._allocation_slots = {REFERENCE: 2}
    outcome = asyncio.run(agent._ensure_model(REFERENCE, {}))
    assert outcome == {"model": REFERENCE, "status": "ready"}
    plan = adapter.plan_for(REFERENCE)
    assert (plan.parallel, plan.context) == (2, 8192) and plan.model_path.endswith("tiny-Q4_K_M.gguf")  # 2 slots x 4096
    models = asyncio.run(agent._announce())
    item = next(m for m in models if m["name"] == REFERENCE)
    assert item["runtime"] == "llamacpp" and item["loaded"] is False
    assert item["context_loaded"] == 4096 and item["size_bytes"] == len(DATA)
    inventory = agent._installed_inventory(agent._registry)
    assert {"name": REFERENCE, "size_bytes": len(DATA)} in inventory


def test_an_allocation_that_does_not_fit_the_video_memory_fails_with_insufficient_vram(tmp_path, monkeypatch):
    adapter, _ = make_adapter(tmp_path)
    monkeypatch.setattr(agent_module, "gpu_memory_gb", lambda: (1.0, 0.1))
    agent = make_agent(adapter)
    agent._allocation_artifacts = {REFERENCE: WIRE}
    outcome = asyncio.run(agent._ensure_model(REFERENCE, {}))
    assert (outcome["status"], outcome["code"]) == ("failed", "insufficient_vram")


def test_an_allocation_with_a_wrong_hash_is_failed_and_leaves_no_file(tmp_path):
    adapter, _ = make_adapter(tmp_path)
    agent = make_agent(adapter)
    agent._allocation_artifacts = {REFERENCE: {**WIRE, "sha256": "f" * 64}}
    outcome = asyncio.run(agent._ensure_model(REFERENCE, {}))
    assert (outcome["status"], outcome["code"]) == ("failed", "hash_mismatch")
    assert adapter.installed() == []


def test_an_allocation_without_the_gateways_figures_is_not_downloaded(tmp_path):
    adapter, fake = make_adapter(tmp_path)
    outcome = asyncio.run(make_agent(adapter)._ensure_model(REFERENCE, {}))
    assert (outcome["status"], outcome["code"]) == ("failed", "artifact_required") and fake.requests == []


def test_an_ollama_allocation_pulls_through_the_adapter_contract(tmp_path, monkeypatch):
    calls = []

    async def install(model, *, artifact=None, progress=None):
        calls.append((model, artifact))

    async def no_cloud(_url, _model):
        return None

    monkeypatch.setattr(agent_module, "refuse_cloud_model", no_cloud)
    agent = make_agent(runtime="ollama")
    agent._ollama.install_model = install
    outcome = asyncio.run(agent._ensure_model("new-model:1b", {}))
    assert calls == [("new-model:1b", None)]
    assert outcome["status"] == "failed" and outcome["code"] == "model_not_available"  # the fake installed nothing


def test_a_plain_ollama_name_is_not_sent_to_llamacpp(tmp_path, monkeypatch):
    adapter, _ = make_adapter(tmp_path)
    agent = make_agent(adapter)
    assert agent._runtime_for("qwen3:8b", {}, llama_ok=False) == "ollama"
    assert agent._runtime_for("hf.co/acme/tiny-gguf:Q4_K_M", {}, llama_ok=True) == "llamacpp"


# --- the benchmark --------------------------------------------------------------------------------


class ContractOnly:
    """A runtime adapter with only the contract method ``stream_chat``."""

    name = "contract-only"

    def __init__(self):
        self.requests = []

    async def stream_chat(self, request):
        self.requests.append(request)
        yield Chunk(content="hello")
        yield Chunk(finish_reason="stop", usage={"prompt_tokens": 3, "completion_tokens": 5})


def test_the_benchmark_streams_through_the_runtime_contract():
    adapter = ContractOnly()
    report = asyncio.run(run_benchmark(adapter, "m", levels=(1,), prompt_count=1, max_tokens=4, probe=lambda: None))
    assert report.levels and report.levels[0].fits and report.levels[0].tokens_per_second
    assert adapter.requests and adapter.requests[0]["model"] == "m" and adapter.requests[0]["params"]["max_tokens"] in (1, 4)


def test_the_cli_benchmark_plans_loads_measures_and_stops_an_installed_gguf_model(tmp_path):
    from cli.benchmark_llama import llamacpp_target, run_llamacpp_benchmark

    class Serving(LlamaCppAdapter):
        """The real adapter for files and plans; the server process is replaced by a canned answer."""
        events = []

        def executable(self):
            return Path(sys.executable)

        async def load(self, model, plan):
            Serving.events.append(("load", model, (plan or self.plan_for(model)).parallel))

        async def stop(self):
            Serving.events.append(("stop",))

        async def stream_chat(self, request):
            yield Chunk(content="hi")
            yield Chunk(finish_reason="stop", usage={"prompt_tokens": 1, "completion_tokens": 3})

    fetcher = ModelFetcher(tmp_path / "llamacpp" / "models", client=FakeHf().client, disk_free=lambda _f: 10**12, disk_floor_bytes=0)
    installer = Serving(tmp_path / "llamacpp", fetcher=fetcher)
    asyncio.run(installer.install_model(REFERENCE, artifact=WIRE))
    assert llamacpp_target(tmp_path / "llamacpp", "hf.co/acme/none:Q8_0", Serving) is None  # not installed
    target = llamacpp_target(tmp_path / "llamacpp", REFERENCE, Serving)
    assert target is not None

    class Settings:
        class safety:
            safety_free_bytes = 0

    report = asyncio.run(
        run_llamacpp_benchmark(target, REFERENCE, Settings, levels=(1, 2), prompt_count=1, max_tokens=4, probe=lambda: (0.0, 24.0))
    )
    assert [r.concurrency for r in report.levels] == [1, 2] and all(r.tokens_per_second for r in report.levels)
    assert Serving.events[0] == ("load", REFERENCE, 2) and Serving.events[-1] == ("stop",)
