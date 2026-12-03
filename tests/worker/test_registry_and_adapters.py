"""Registry detection/refresh and Ollama/vLLM adapters against fake servers.

Feature: worker-runtimes
Property 11, 12, 13, 20, 24. Validates: Requirements 5.3-5.7, 6.1, 6.2, 7.2, 8.4, 8.5.
No hypothesis: seeded random + parametrize.
"""
import itertools
import random
import socket
import sys
import threading
from pathlib import Path

import httpx
import pytest

ROOT = Path(__file__).resolve().parents[2]
sys.modules.pop("app", None)
sys.path.insert(0, str(ROOT / "pleiades-worker"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from app.runtime.base import GenParams  # noqa: E402
from app.runtime.ollama import OllamaRuntime  # noqa: E402
from app.runtime.registry import RuntimeRegistry  # noqa: E402
from app.runtime.vllm import VllmRuntime, VllmRuntimeError  # noqa: E402
from fakes import (  # noqa: E402
    FakeOllamaRuntime,
    FakeOllamaServer,
    FakeVllmRuntime,
    FakeVllmServer,
)

MSGS = [{"role": "user", "content": "hi"}]


def _closed_url() -> str:
    s = socket.socket()
    s.bind(("127.0.0.1", 0))
    port = s.getsockname()[1]
    s.close()
    return f"http://127.0.0.1:{port}"


class _BlackHole:
    """Accepts connections and never answers (to trigger client timeouts)."""

    def __init__(self):
        self._sock = socket.socket()
        self._sock.bind(("127.0.0.1", 0))
        self._sock.listen(5)
        self._sock.settimeout(0.1)
        self._conns = []
        self._stop = threading.Event()
        self._t = threading.Thread(target=self._run, daemon=True)

    def _run(self):
        while not self._stop.is_set():
            try:
                self._conns.append(self._sock.accept()[0])
            except OSError:
                continue

    @property
    def base_url(self):
        return f"http://127.0.0.1:{self._sock.getsockname()[1]}"

    def __enter__(self):
        self._t.start()
        return self

    def __exit__(self, *exc):
        self._stop.set()
        self._t.join(timeout=5)
        for c in self._conns:
            c.close()
        self._sock.close()


# ------------------------------------------------------------ Property 11
@pytest.mark.parametrize(
    "mode,o_up,v_up",
    list(itertools.product(["auto", "ollama", "vllm"], [True, False], [True, False])),
)
def test_registry_activation_matches_mode_and_availability(mode, o_up, v_up):
    o = FakeOllamaRuntime(["a"], up=o_up)
    v = FakeVllmRuntime(["b"], up=v_up)
    reg = RuntimeRegistry({"ollama": o, "vllm": v}, mode=mode)
    expected = [
        n for n, up in (("ollama", o_up), ("vllm", v_up)) if up and mode in ("auto", n)
    ]
    assert [r.name for r in reg.active_runtimes()] == expected
    # forced mode never probes the other adapter
    if mode == "ollama":
        assert v.calls == 0
    if mode == "vllm":
        assert o.calls == 0


def test_registry_rejects_invalid_mode():
    with pytest.raises(ValueError, match="auto, ollama, vllm"):
        RuntimeRegistry({}, mode="tgi")


@pytest.mark.parametrize("mode", ["auto", "ollama", "vllm"])
def test_registry_detects_real_adapters_against_fake_servers(mode):
    with FakeOllamaServer(models=["llama3"]) as osrv, FakeVllmServer(models=["qwen"]) as vsrv:
        reg = RuntimeRegistry(
            {"ollama": OllamaRuntime(osrv.base_url), "vllm": VllmRuntime(vsrv.base_url, api_key="")},
            mode=mode,
        )
        names = [r.name for r in reg.active_runtimes()]
        assert names == (["ollama", "vllm"] if mode == "auto" else [mode])
        if mode == "vllm":
            assert osrv.requests == []
        if mode == "ollama":
            assert vsrv.requests == []


def test_registry_auto_with_one_server_down_keeps_the_other():
    with FakeOllamaServer(models=["llama3"]) as osrv:
        reg = RuntimeRegistry(
            {"ollama": OllamaRuntime(osrv.base_url), "vllm": VllmRuntime(_closed_url(), api_key="")},
            mode="auto",
        )
        assert [r.name for r in reg.active_runtimes()] == ["ollama"]
        assert reg.resolve("llama3").name == "ollama"


def test_registry_none_available_is_empty_not_error():
    reg = RuntimeRegistry(
        {"ollama": OllamaRuntime(_closed_url()), "vllm": VllmRuntime(_closed_url(), api_key="")},
        mode="auto",
    )
    assert reg.active_runtimes() == []
    assert reg.resolve("x") is None


# ------------------------------------------------------- duplicate preference
@pytest.mark.parametrize(
    "preference,winner",
    [(["ollama", "vllm"], "ollama"), (["vllm", "ollama"], "vllm"), (("vllm",), "vllm"), ([], "ollama")],
)
def test_duplicate_model_resolves_by_preference(preference, winner):
    o = FakeOllamaRuntime(["both", "only-o"])
    v = FakeVllmRuntime(["both", "only-v"])
    reg = RuntimeRegistry({"ollama": o, "vllm": v}, mode="auto", preference=preference)
    assert reg.resolve("both").name == winner
    assert reg.resolve("only-o").name == "ollama"
    assert reg.resolve("only-v").name == "vllm"
    assert reg.resolve("missing") is None


def test_duplicate_falls_back_when_preferred_is_down():
    o = FakeOllamaRuntime(["both"], up=False)
    v = FakeVllmRuntime(["both"])
    reg = RuntimeRegistry({"ollama": o, "vllm": v}, mode="auto")
    assert reg.resolve("both").name == "vllm"


# ------------------------------------------------------------ Property 12
@pytest.mark.parametrize("seed", range(10))
def test_refresh_reflects_availability_changes_without_restart(seed):
    rng = random.Random(seed)
    o = FakeOllamaRuntime(["a"])
    v = FakeVllmRuntime(["b"])
    reg = RuntimeRegistry({"ollama": o, "vllm": v}, mode="auto")
    for _ in range(12):
        o.up, v.up = rng.random() < 0.5, rng.random() < 0.5
        o.models = [f"o{rng.randint(0, 3)}"]
        v.models = [f"v{rng.randint(0, 3)}"]
        reg.refresh()
        assert [r.name for r in reg.active_runtimes()] == [
            n for n, up in (("ollama", o.up), ("vllm", v.up)) if up
        ]
        assert reg.models_for("ollama") == (o.models if o.up else [])
        assert reg.models_for("vllm") == (v.models if v.up else [])


def test_refresh_with_real_server_model_list_change():
    with FakeOllamaServer(models=["m1"]) as srv:
        reg = RuntimeRegistry({"ollama": OllamaRuntime(srv.base_url)}, mode="auto")
        assert reg.models_for("ollama") == ["m1"]
        srv.models = ["m1", "m2"]
        reg.refresh()
        assert reg.models_for("ollama") == ["m1", "m2"]


def test_refresh_after_server_goes_down_drops_runtime():
    srv = FakeVllmServer(models=["q"]).start()
    reg = RuntimeRegistry({"vllm": VllmRuntime(srv.base_url, api_key="")}, mode="auto")
    assert reg.models_for("vllm") == ["q"]
    srv.stop()
    reg.refresh()
    assert reg.active_runtimes() == []


# ------------------------------------------------------------ Property 13
@pytest.mark.parametrize("seed", range(8))
def test_list_models_returns_exactly_server_names(seed):
    rng = random.Random(seed)
    names = [f"model-{rng.randint(0, 999)}:{rng.choice(['7b', 'latest', 'q4'])}" for _ in range(rng.randint(0, 6))]
    with FakeOllamaServer(models=names) as osrv, FakeVllmServer(models=names) as vsrv:
        assert OllamaRuntime(osrv.base_url).list_models() == names
        assert VllmRuntime(vsrv.base_url, api_key="").list_models() == names
        assert osrv.requests[0]["path"] == "/api/tags"
        assert vsrv.requests[0]["path"] == "/v1/models"


# ------------------------------------------------------------ Ollama generate
def test_ollama_generate_returns_message_content():
    with FakeOllamaServer(models=["m"], reply="olá") as srv:
        res = OllamaRuntime(srv.base_url).generate("m", MSGS, GenParams())
        assert res.text == "olá"
        body = srv.requests[-1]["body"]
        assert body["model"] == "m" and body["messages"] == MSGS and body["stream"] is False


@pytest.mark.parametrize("status", [500, 502, 503])
def test_ollama_5xx_raises(status):
    with FakeOllamaServer(models=["m"], status=status) as srv:
        rt = OllamaRuntime(srv.base_url)
        with pytest.raises(httpx.HTTPStatusError):
            rt.generate("m", MSGS, GenParams())
        with pytest.raises(httpx.HTTPStatusError):
            rt.list_models()


def test_ollama_generate_timeout():
    with _BlackHole() as hole:
        with pytest.raises(httpx.TimeoutException):
            OllamaRuntime(hole.base_url, timeout=1).generate("m", MSGS, GenParams(timeout_seconds=0.3))


# ------------------------------------------------------------ Property 20
@pytest.mark.parametrize("seed", range(10))
def test_vllm_generate_sends_params_and_extracts_content(seed):
    rng = random.Random(seed)
    temp = round(rng.uniform(0, 2), 2)
    max_tokens = rng.choice([None, rng.randint(1, 4096)])
    reply = f"resp-{rng.randint(0, 10**6)} ✓"
    with FakeVllmServer(models=["m"], reply=reply) as srv:
        res = VllmRuntime(srv.base_url, api_key="").generate(
            "m", MSGS, GenParams(temperature=temp, max_tokens=max_tokens)
        )
        assert res.text == reply
        req = srv.requests[-1]
        assert req["path"] == "/v1/chat/completions"
        body = req["body"]
        assert body["stream"] is False and body["model"] == "m" and body["messages"] == MSGS
        assert body["temperature"] == temp
        if max_tokens is None:
            assert "max_tokens" not in body
        else:
            assert body["max_tokens"] == max_tokens


def test_vllm_reasoning_content_is_not_returned_as_text(caplog):
    with FakeVllmServer(models=["m"], reply="final", reasoning_content="thinking...") as srv:
        res = VllmRuntime(srv.base_url, api_key="").generate("m", MSGS, GenParams())
        assert res.text == "final"
        assert res.raw["choices"][0]["message"]["reasoning_content"] == "thinking..."


def test_vllm_reasoning_only_returns_empty_text_and_warns(caplog):
    with FakeVllmServer(models=["m"], reply="", reasoning_content="thinking...") as srv:
        with caplog.at_level("WARNING"):
            res = VllmRuntime(srv.base_url, api_key="").generate("m", MSGS, GenParams())
    assert res.text == ""
    assert "reasoning_content" in caplog.text
    assert "thinking..." not in caplog.text


# ------------------------------------------------------------ Property 24
@pytest.mark.parametrize("key", ["sk-test-1", "k" * 40, "a-b/c=="])
def test_vllm_sends_bearer_on_every_call(key):
    with FakeVllmServer(models=["m"], api_key=key) as srv:
        rt = VllmRuntime(srv.base_url, api_key=key)
        assert rt.health_check().ok is True
        assert rt.list_models() == ["m"]
        assert rt.generate("m", MSGS, GenParams()).text == "ok"
        assert len(srv.requests) == 3
        assert all(r["headers"].get("Authorization") == f"Bearer {key}" for r in srv.requests)


def test_vllm_no_key_sends_no_authorization_header():
    with FakeVllmServer(models=["m"]) as srv:
        rt = VllmRuntime(srv.base_url, api_key="")
        assert rt.has_api_key is False
        rt.list_models()
        assert "Authorization" not in srv.requests[0]["headers"]


def test_vllm_api_key_from_env(monkeypatch):
    monkeypatch.setenv("PLEIADES_VLLM_API_KEY", "env-key")
    with FakeVllmServer(models=["m"], api_key="env-key") as srv:
        assert VllmRuntime(srv.base_url).list_models() == ["m"]


@pytest.mark.parametrize("status", [401, 403])
def test_vllm_auth_failure_marks_unavailable_without_leaking_key(status, caplog):
    secret = "super-secret-key-123"
    with FakeVllmServer(models=["m"], status=status) as srv:
        rt = VllmRuntime(srv.base_url, api_key=secret)
        with caplog.at_level("DEBUG"):
            h = rt.health_check()
            with pytest.raises(VllmRuntimeError) as ei:
                rt.generate("m", MSGS, GenParams())
        assert h.ok is False and h.detail == "vllm_auth_failed"
        assert ei.value.reason == "vllm_auth_failed"
        assert ei.value.error_type == "runtime_unavailable"
        assert secret not in caplog.text and secret not in str(ei.value) and secret not in repr(rt)


def test_vllm_wrong_key_gets_401_from_server_and_registry_drops_it():
    with FakeVllmServer(models=["m"], api_key="right") as srv:
        rt = VllmRuntime(srv.base_url, api_key="wrong")
        with pytest.raises(VllmRuntimeError) as ei:
            rt.list_models()
        assert ei.value.reason == "vllm_auth_failed"
        reg = RuntimeRegistry({"vllm": rt}, mode="auto")
        assert reg.active_runtimes() == []
        assert reg.resolve("m") is None


# ------------------------------------------------------------ vLLM errors
@pytest.mark.parametrize("status", [500, 503])
def test_vllm_5xx_is_runtime_unavailable(status):
    with FakeVllmServer(models=["m"], status=status) as srv:
        with pytest.raises(VllmRuntimeError) as ei:
            VllmRuntime(srv.base_url, api_key="").generate("m", MSGS, GenParams())
        assert ei.value.error_type == "runtime_unavailable"
        assert ei.value.reason == f"http_{status}"


def test_vllm_timeout_is_runtime_timeout_and_does_not_leak_prompt():
    with _BlackHole() as hole:
        rt = VllmRuntime(hole.base_url, api_key="k-secret")
        msgs = [{"role": "user", "content": "PROMPT-SECRET"}]
        with pytest.raises(VllmRuntimeError) as ei:
            rt.generate("m", msgs, GenParams(timeout_seconds=0.3))
        assert ei.value.error_type == "runtime_timeout"
        assert "PROMPT-SECRET" not in str(ei.value) and "k-secret" not in str(ei.value)


def test_vllm_connection_refused_is_runtime_unavailable():
    with pytest.raises(VllmRuntimeError) as ei:
        VllmRuntime(_closed_url(), api_key="").list_models()
    assert ei.value.error_type == "runtime_unavailable" and ei.value.reason == "connection_error"
    assert VllmRuntime(_closed_url(), api_key="").health_check().ok is False
