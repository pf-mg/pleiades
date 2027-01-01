"""Model push and removal in the worker: checks, progress, cancel, stall, timeout, the shared lock, and the hello."""
import asyncio
import json
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest
from hypothesis import given, settings
from hypothesis import strategies as st
from websockets.asyncio.server import serve

from cli import agent as agent_module
from cli import model_push as mp
from cli.agent import CAPABILITIES, Agent, RuntimeSettings, build_registry
from cli.model_push import ModelOperations

GIB = 1024**3
OK = {"runtimes": {"ollama": {"ok": True, "issues": []}, "vllm": {"ok": True, "issues": []}}}


@pytest.fixture(autouse=True)
def isolated_agent(tmp_path, monkeypatch):
    """The agent under test never reads or writes the real state folder and never uses a proxy of the machine."""
    monkeypatch.setenv("PLEIADES_WORKER_HOME", str(tmp_path / "state"))
    monkeypatch.setattr(agent_module, "server_proxy_url", lambda url: None)


class FakeOllama(ThreadingHTTPServer):
    """``/api/tags``, ``/api/pull`` (scripted stream), ``/api/copy``, ``/api/delete``, ``/api/ps`` and unload."""

    def __init__(self):
        super().__init__(("127.0.0.1", 0), self.Handler)
        self.models = {"present:latest": 500}
        self.cloud: set[str] = set()
        self.loaded: set[str] = set()
        self.pull_script = [(0.0, {"status": "pulling manifest"})]
        self.pull_hold = 0.0  # seconds to keep the stream open after the script
        self.pull_gate = threading.Event()  # when set to "blocking", the stream waits for it
        self.pulls: list[str] = []
        self.pull_closed = threading.Event()
        self.pull_active = 0
        self.max_active = 0
        self.deleted: list[str] = []
        self.unloaded: list[str] = []
        self.copies: list[tuple[str, str]] = []
        threading.Thread(target=self.serve_forever, daemon=True).start()

    @property
    def url(self):
        return f"http://127.0.0.1:{self.server_port}"

    @staticmethod
    def tagged(name):
        return name if ":" in name else f"{name}:latest"

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):
            pass

        def _json(self, status, body):
            raw = json.dumps(body).encode()
            self.send_response(status)
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def _body(self):
            length = int(self.headers.get("Content-Length") or 0)
            return json.loads(self.rfile.read(length)) if length else {}

        def do_GET(self):
            s = self.server
            if self.path == "/api/ps":
                return self._json(200, {"models": [{"name": n, "size": 1, "size_vram": 1} for n in sorted(s.loaded)]})
            entries = [
                {"name": n, "size": size, **({"remote_host": "https://cloud.invalid"} if n in s.cloud else {})}
                for n, size in s.models.items()
            ]
            self._json(200, {"models": entries})

        def do_DELETE(self):
            body = self._body()
            name = self.server.tagged(body["model"])
            self.server.deleted.append(name)
            if self.server.models.pop(name, None) is None:
                return self._json(404, {"error": "not found"})
            self._json(200, {})

        def do_POST(self):
            s, body = self.server, self._body()
            if self.path == "/api/generate":
                s.unloaded.append(body["model"])
                s.loaded.discard(body["model"])
                return self._json(200, {})
            if self.path == "/api/copy":
                s.copies.append((body["source"], body["destination"]))
                s.models[s.tagged(body["destination"])] = s.models[s.tagged(body["source"])]
                return self._json(200, {})
            s.pulls.append(body["model"])
            s.pull_active += 1
            s.max_active = max(s.max_active, s.pull_active)
            self.send_response(200)
            self.end_headers()
            try:
                for delay, line in s.pull_script:
                    time.sleep(delay)
                    self.wfile.write(json.dumps(line).encode() + b"\n")
                    self.wfile.flush()
                    if "error" in line:
                        return
                deadline = time.monotonic() + s.pull_hold
                while time.monotonic() < deadline:
                    time.sleep(0.02)
                    self.wfile.write(b"\n")  # a closed connection raises here
                    self.wfile.flush()
                s.models[s.tagged(body["model"])] = 4 * GIB if "big" in body["model"] else 1234
                self.wfile.write(b'{"status":"success"}\n')
            except (BrokenPipeError, ConnectionError, OSError):
                s.pull_closed.set()
            finally:
                s.pull_active -= 1


@pytest.fixture
def ollama():
    server = FakeOllama()
    yield server
    server.shutdown()
    server.server_close()


class Socket:
    def __init__(self):
        self.sent = []

    async def send(self, ws, message):
        self.sent.append(message)

    def of(self, kind):
        return [m for m in self.sent if m["type"] == kind]


def layer(done, total=1000, digest="sha256:aaa", status="pulling aaa"):
    return {"status": status, "digest": digest, "total": total, "completed": done}


def make_ops(ollama, socket, **options):
    values = {
        "ollama_url": ollama.url,
        "send": socket.send,
        "pull_lock": asyncio.Lock(),
        "is_busy": lambda m: False,
        "is_allocated": lambda m: False,
        "disk_free": lambda: 100 * GIB,
        "disk_floor_bytes": GIB,
        **options,
    }
    return ModelOperations(**values)


async def settle(ops):
    await asyncio.gather(*list(ops._tasks), return_exceptions=True)


def run_push(ollama, message, **options):
    socket = Socket()

    async def go():
        ops = make_ops(ollama, socket, **options)
        await ops.start_push(None, message)
        await settle(ops)

    asyncio.run(go())
    return socket


def result_of(socket):
    results = socket.of("model_push_result")
    assert len(results) == 1, socket.sent
    return results[0]


# --- reference format --------------------------------------------------------------------


@pytest.mark.parametrize("ref", ["llama3", "llama3:8b", "library/llama3.1:8b-instruct-q4_K_M", "a/b", "my_model-2:Q4_0"])
def test_a_reference_in_the_format_is_valid(ref):
    assert mp.valid_reference(ref)


@pytest.mark.parametrize(
    "ref",
    ["", "Llama3", "host.example/ns/m", "http://x/y", "a/b/c", "m@sha256:abc", "m..x", "m ", " m", "m\n", "-m", "a" * 201, None, 5],
)
def test_a_reference_outside_the_format_is_refused(ref):
    assert not mp.valid_reference(ref)


@settings(max_examples=100)
@given(st.text(max_size=60))
def test_valid_reference_never_accepts_a_host_scheme_or_whitespace(raw):
    if mp.valid_reference(raw):
        assert "://" not in raw and "@" not in raw and ".." not in raw and not any(c.isspace() for c in raw)
        assert raw.count("/") <= 1


def test_mirror_is_a_host_name_with_an_optional_port():
    assert mp.valid_mirror("mirror.example.org") and mp.valid_mirror("mirror.example.org:5000")
    for bad in ("https://mirror.example.org", "user" + "@" + "mirror.example.org", "mirror.example.org/path", "", None, "m irror"):
        assert not mp.valid_mirror(bad)
    assert mp.mirror_reference("llama3:8b", "m.example.org") == "m.example.org/library/llama3:8b"
    assert mp.mirror_reference("ns/m", "m.example.org") == "m.example.org/ns/m"


# --- push --------------------------------------------------------------------------------


def test_push_streams_progress_at_most_once_per_second_and_reports_the_inventory(ollama):
    ollama.pull_script = [(0.0, {"status": "pulling manifest"})] + [(0.01, layer(done * 100)) for done in range(1, 11)]
    socket = run_push(ollama, {"type": "model_push", "model": "tiny"}, progress_interval=0.1)
    progress = socket.of("model_push_progress")
    assert 1 <= len(progress) < 11  # throttled: not one message per line
    assert progress[0] == {"type": "model_push_progress", "model": "tiny", "bytes_done": 0, "bytes_total": 0}
    done = [p["bytes_done"] for p in progress]
    assert done == sorted(done) and all(p["bytes_total"] in (0, 1000) for p in progress)
    result = result_of(socket)
    assert result["status"] == "completed" and result["size_bytes"] == 1234 and "code" not in result
    assert {"name": "tiny:latest", "size_bytes": 1234} in result["installed"]
    assert ollama.pulls == ["tiny"]


def test_push_sends_at_most_one_progress_per_interval(ollama):
    ollama.pull_script = [(0.0, layer(i)) for i in range(0, 500, 5)]
    socket = run_push(ollama, {"type": "model_push", "model": "tiny"}, progress_interval=60.0)
    assert len(socket.of("model_push_progress")) == 1


def test_push_of_an_installed_model_completes_without_a_download(ollama):
    socket = run_push(ollama, {"type": "model_push", "model": "present"})
    assert result_of(socket)["status"] == "completed"
    assert ollama.pulls == []


@pytest.mark.parametrize(
    "model, code",
    [("Bad Name", "invalid_model_reference"), ("host.example/ns/m", "invalid_model_reference"), ("m:cloud", "cloud_model"), ("m-cloud", "cloud_model")],
)
def test_push_repeats_the_format_and_cloud_checks(ollama, model, code):
    socket = run_push(ollama, {"type": "model_push", "model": model})
    assert (result_of(socket)["status"], result_of(socket)["code"]) == ("failed", code)
    assert ollama.pulls == []


def test_push_refuses_a_model_that_ollama_lists_as_remote(ollama):
    ollama.models["hosted:latest"] = 0
    ollama.cloud.add("hosted:latest")
    socket = run_push(ollama, {"type": "model_push", "model": "hosted"})
    assert result_of(socket)["code"] == "cloud_model" and ollama.pulls == []


def test_push_refuses_an_unknown_disk_and_a_full_disk_before_any_download(ollama):
    socket = run_push(ollama, {"type": "model_push", "model": "tiny"}, disk_free=lambda: None)
    assert result_of(socket)["code"] == "disk_unknown"
    socket = run_push(ollama, {"type": "model_push", "model": "tiny"}, disk_free=lambda: GIB // 2)
    assert result_of(socket)["code"] == "insufficient_disk"
    assert ollama.pulls == []


def test_push_stops_when_the_streamed_size_does_not_fit_the_disk(ollama):
    ollama.pull_script = [(0.0, layer(10, total=50 * GIB))]
    socket = run_push(ollama, {"type": "model_push", "model": "huge"}, disk_free=lambda: 10 * GIB)
    assert (result_of(socket)["status"], result_of(socket)["code"]) == ("failed", "insufficient_disk")
    assert "tiny:latest" not in ollama.models


def test_push_downloads_only_from_ollama_or_the_announced_mirror(ollama):
    socket = run_push(ollama, {"type": "model_push", "model": "tiny", "mirror": "evil.example.org"}, registry_mirror=lambda: "mirror.example.org")
    assert result_of(socket)["code"] == "model_source_not_allowed"
    for bad in ("https://mirror.example.org", "mirror.example.org/x", ""):
        socket = run_push(ollama, {"type": "model_push", "model": "tiny", "mirror": bad})
        assert result_of(socket)["code"] == "model_source_not_allowed"
    assert ollama.pulls == []


def test_push_from_the_mirror_stores_the_plain_reference(ollama):
    socket = run_push(ollama, {"type": "model_push", "model": "tiny", "mirror": "mirror.example.org:5000"}, registry_mirror=lambda: "mirror.example.org:5000")
    assert result_of(socket)["status"] == "completed"
    assert ollama.pulls == ["mirror.example.org:5000/library/tiny"]
    assert ollama.copies == [("mirror.example.org:5000/library/tiny:latest", "tiny")] or ollama.copies == [("mirror.example.org:5000/library/tiny", "tiny")]
    assert "tiny:latest" in ollama.models
    assert not any(name.startswith("mirror.example.org") for name in ollama.models)


def test_push_uses_the_mirror_of_the_policy_when_the_message_has_none(ollama):
    run_push(ollama, {"type": "model_push", "model": "tiny"}, registry_mirror=lambda: "mirror.example.org")
    assert ollama.pulls == ["mirror.example.org/library/tiny"]


def test_push_reports_a_registry_error_code(ollama):
    ollama.pull_script = [(0.0, {"error": "pull model manifest: file does not exist"})]
    assert result_of(run_push(ollama, {"type": "model_push", "model": "ghost"}))["code"] == "model_not_found"


def test_push_that_reports_no_progress_for_the_stall_time_fails_stalled(ollama):
    ollama.pull_script = [(0.0, layer(100))]
    ollama.pull_hold = 5.0
    # the fake keeps the stream open with blank lines, so only the absence of progress can end it
    started = time.monotonic()
    socket = run_push(ollama, {"type": "model_push", "model": "tiny"}, stall_seconds=0.4)
    assert (result_of(socket)["status"], result_of(socket)["code"]) == ("failed", "stalled")
    assert time.monotonic() - started < 3
    assert ollama.pull_closed.wait(2)  # the download was closed


def test_push_that_lasts_longer_than_the_limit_fails_with_timeout(ollama):
    ollama.pull_script = [(0.05, layer(i)) for i in range(1, 80)]  # always moving
    socket = run_push(ollama, {"type": "model_push", "model": "tiny"}, timeout_seconds=0.4, stall_seconds=30)
    assert (result_of(socket)["status"], result_of(socket)["code"]) == ("failed", "timeout")


def test_cancel_stops_the_download_and_reports_cancelled(ollama):
    ollama.pull_script = [(0.0, layer(100))]
    ollama.pull_hold = 10.0
    socket = Socket()

    async def go():
        ops = make_ops(ollama, socket)
        await ops.start_push(None, {"type": "model_push", "model": "tiny"})
        for _ in range(100):
            if socket.of("model_push_progress"):
                break
            await asyncio.sleep(0.05)
        assert ops.pushing() == "tiny"
        await ops.cancel_push({"type": "model_push_cancel", "model": "other"})  # another model: ignored
        assert ops.pushing() == "tiny"
        await ops.cancel_push({"type": "model_push_cancel", "model": "tiny"})
        assert ops.pushing() is None

    asyncio.run(go())
    assert result_of(socket)["status"] == "cancelled"
    assert ollama.pull_closed.wait(2)
    assert "tiny:latest" not in ollama.models


def test_a_second_push_while_one_runs_is_refused_and_the_same_one_is_ignored(ollama):
    ollama.pull_script = [(0.0, layer(100))]
    ollama.pull_hold = 0.6
    socket = Socket()

    async def go():
        ops = make_ops(ollama, socket)
        await ops.start_push(None, {"type": "model_push", "model": "tiny"})
        await asyncio.sleep(0.2)
        await ops.start_push(None, {"type": "model_push", "model": "tiny"})
        await ops.start_push(None, {"type": "model_push", "model": "second"})
        await settle(ops)

    asyncio.run(go())
    codes = {(r["model"], r["status"], r.get("code")) for r in socket.of("model_push_result")}
    assert codes == {("second", "failed", "push_in_progress"), ("tiny", "completed", None)}
    assert ollama.pulls == ["tiny"]


def test_the_end_of_the_connection_stops_the_push_without_a_message(ollama):
    ollama.pull_script = [(0.0, layer(100))]
    ollama.pull_hold = 10.0
    socket = Socket()

    async def go():
        ops = make_ops(ollama, socket)
        await ops.start_push(None, {"type": "model_push", "model": "tiny"})
        await asyncio.sleep(0.3)
        await ops.stop()

    asyncio.run(go())
    assert socket.of("model_push_result") == [] and ollama.pull_closed.wait(2)


# --- the shared lock ---------------------------------------------------------------------


def test_a_push_waits_for_the_lock_of_an_allocation_pull(ollama):
    socket, lock = Socket(), asyncio.Lock()

    async def go():
        ops = make_ops(ollama, socket, pull_lock=lock)
        async with lock:  # an Allocation pull is running
            await ops.start_push(None, {"type": "model_push", "model": "tiny"})
            await asyncio.sleep(0.4)
            assert ollama.pulls == [] and socket.of("model_push_result") == []
        await settle(ops)

    asyncio.run(go())
    assert result_of(socket)["status"] == "completed"


def test_an_allocation_pull_and_a_push_never_download_at_the_same_time(ollama, tmp_path):
    ollama.pull_script = [(0.15, layer(100))]

    async def go():
        agent = Agent("http://127.0.0.1:1", "t", "w", RuntimeSettings(ollama_url=ollama.url, vllm_url="http://127.0.0.1:9", runtime="ollama"))
        agent._registry = build_registry(agent.settings, agent._vllm_adapter)
        await agent._manager.discover()  # the runtimes the push may use
        agent._security, agent._status = OK, lambda connected: None
        socket = Socket()
        agent._send = socket.send
        agent._model_ops._send = socket.send
        agent._model_ops._disk_free = lambda: 100 * GIB
        outcome = asyncio.create_task(agent._ensure_model("from-allocation", {}))
        await asyncio.sleep(0.05)
        await agent._model_ops.start_push(None, {"type": "model_push", "model": "from-push"})
        assert (await outcome)["status"] == "ready"
        await settle(agent._model_ops)
        assert result_of(socket)["status"] == "completed"

    asyncio.run(go())
    assert sorted(ollama.pulls) == ["from-allocation", "from-push"]
    assert ollama.max_active == 1


# --- removal -----------------------------------------------------------------------------


def run_remove(ollama, model, **options):
    socket = Socket()

    async def go():
        ops = make_ops(ollama, socket, **options)
        await ops.start_remove(None, {"type": "model_remove", "model": model})
        await settle(ops)

    asyncio.run(go())
    results = socket.of("model_remove_result")
    assert len(results) == 1, socket.sent
    return results[0]


def test_remove_deletes_a_listed_model_and_reports_the_inventory(ollama):
    ollama.models["old:latest"] = 7
    result = run_remove(ollama, "old")
    assert result["status"] == "completed" and "code" not in result
    assert ollama.deleted == ["old:latest"]
    assert [m["name"] for m in result["installed"]] == ["present:latest"]


def test_remove_unloads_a_loaded_model_first(ollama):
    ollama.models["old:latest"] = 7
    ollama.loaded.add("old:latest")
    order = []

    async def unload(model):
        order.append(("unload", model, list(ollama.deleted)))

    async def loaded(model):
        return model in ollama.loaded

    assert run_remove(ollama, "old", unload=unload, is_loaded=loaded)["status"] == "completed"
    assert order == [("unload", "old:latest", [])]  # nothing was deleted yet
    assert ollama.deleted == ["old:latest"]


def test_remove_refuses_an_allocated_or_busy_model_and_deletes_nothing(ollama):
    assert run_remove(ollama, "present", is_allocated=lambda m: True)["code"] == "model_allocated"
    assert run_remove(ollama, "present", is_busy=lambda m: True)["code"] == "model_busy"
    assert run_remove(ollama, "Bad Name")["code"] == "invalid_model_reference"
    assert ollama.deleted == []


def test_remove_of_a_model_ollama_does_not_list_deletes_nothing(ollama):
    result = run_remove(ollama, "ghost")
    assert result["status"] == "completed" and ollama.deleted == []


def test_remove_of_the_model_being_downloaded_is_refused(ollama):
    ollama.pull_script = [(0.0, layer(100))]
    ollama.pull_hold = 0.5
    socket = Socket()

    async def go():
        ops = make_ops(ollama, socket)
        await ops.start_push(None, {"type": "model_push", "model": "tiny"})
        await asyncio.sleep(0.2)
        await ops.start_remove(None, {"type": "model_remove", "model": "tiny"})
        await settle(ops)

    asyncio.run(go())
    assert socket.of("model_remove_result")[0]["code"] == "push_in_progress"


# --- the agent: hello, dispatch, inventory -----------------------------------------------


def test_installed_inventory_leaves_cloud_entries_out():
    entries = [{"name": "a:latest", "size": 5}, {"name": "b:cloud", "size": 0}, {"name": "c:latest", "remote_host": "x"}, {"name": "d", "size": -1}]
    assert mp.installed_inventory(entries) == [{"name": "a:latest", "size_bytes": 5}, {"name": "d"}]


def test_the_hello_reports_capabilities_version_inventory_and_disk_free(ollama):
    ollama.models = {"a:latest": 5, "b:latest": 9}
    ollama.cloud = {"b:latest"}
    seen = {}

    async def scenario():
        got = asyncio.Event()

        async def handler(ws):
            seen["hello"] = json.loads(await ws.recv())
            got.set()
            await ws.wait_closed()

        async with serve(handler, "127.0.0.1", 0) as server:
            port = server.sockets[0].getsockname()[1]
            agent = Agent(f"http://127.0.0.1:{port}", "token", "w", RuntimeSettings(ollama_url=ollama.url, vllm_url="http://127.0.0.1:9", runtime="ollama"))
            agent._status = lambda connected: None
            task = asyncio.create_task(agent.run())
            try:
                await asyncio.wait_for(got.wait(), 20)
            finally:
                agent.stop.set()
                await asyncio.wait_for(task, 20)

    asyncio.run(scenario())
    hello = seen["hello"]
    assert {"model_push", "auto_update", "timed_pause"} <= set(hello["capabilities"]) and tuple(hello["capabilities"]) == CAPABILITIES
    assert hello["version"]
    assert [(r["name"], r["kind"], r["status"]) for r in hello["runtimes"]] == [("ollama", "detected", "available")]  # objects, from the Runtime_Manager
    assert hello["installed"] == [{"name": "a:latest", "size_bytes": 5}]
    assert isinstance(hello["hardware"]["disk_free_bytes"], int) and hello["hardware"]["disk_free_bytes"] > 0


def test_a_connected_agent_answers_model_push_and_remove_over_the_socket(ollama):
    ollama.models = {"gone:latest": 5}
    received = []

    async def scenario():
        finished = asyncio.Event()

        async def handler(ws):
            await ws.recv()  # hello
            await ws.send(json.dumps({"type": "policy", "models": [], "auto_update_enabled": True}))
            await ws.send(json.dumps({"type": "model_push", "model": "tiny"}))
            async for raw in ws:
                message = json.loads(raw)
                if message["type"] in ("model_push_result", "model_remove_result"):
                    received.append(message)
                    if message["type"] == "model_push_result":
                        await ws.send(json.dumps({"type": "model_remove", "model": "gone"}))
                    else:
                        finished.set()

        async with serve(handler, "127.0.0.1", 0) as server:
            port = server.sockets[0].getsockname()[1]
            agent = Agent(f"http://127.0.0.1:{port}", "token", "w", RuntimeSettings(ollama_url=ollama.url, vllm_url="http://127.0.0.1:9", runtime="ollama"))
            agent._status = lambda connected: None
            task = asyncio.create_task(agent.run())
            try:
                await asyncio.wait_for(finished.wait(), 20)
            finally:
                agent.stop.set()
                await asyncio.wait_for(task, 20)

    asyncio.run(scenario())
    assert [(m["type"], m["status"]) for m in received] == [("model_push_result", "completed"), ("model_remove_result", "completed")]
    assert received[0]["installed"] and "gone:latest" not in {m["name"] for m in received[1]["installed"]}


def test_disk_free_reads_the_volume_of_the_models_folder(tmp_path):
    from cli.system_info import disk_free_bytes

    free = disk_free_bytes(tmp_path / "not" / "created" / "yet")
    assert isinstance(free, int) and free > 0


def test_the_hello_reports_the_free_disk_of_each_runtime_and_the_llamacpp_folder_is_its_own(tmp_path, monkeypatch):
    from cli import agent as agent_module
    monkeypatch.setattr(agent_module, "disk_free_bytes", lambda folder=None: 7 if folder is not None else 99)
    agent = object.__new__(agent_module.Agent)
    agent._llamacpp = type("L", (), {"models_dir": tmp_path / "models"})()
    assert agent._disk_figures(42) == {"ollama": 42, "llamacpp": 7}
    assert agent._disk_figures(None) == {"llamacpp": 7}


def test_the_hugging_face_token_comes_from_the_environment_then_the_settings_file(monkeypatch):
    from cli.agent import RuntimeSettings
    monkeypatch.delenv("PLEIADES_HF_TOKEN", raising=False)
    assert RuntimeSettings.from_env({"hf_token": " from-file "}).hf_token == "from-file"
    assert RuntimeSettings.from_env({"hf_token": 5}).hf_token == ""
    monkeypatch.setenv("PLEIADES_HF_TOKEN", "from-env")
    settings = RuntimeSettings.from_env({"hf_token": "from-file"})
    assert settings.hf_token == "from-env" and "from-env" not in repr(settings)
