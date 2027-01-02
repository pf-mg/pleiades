"""Named llama.cpp builds side by side (spec distributed-inference-workers, task 16.3).

The installer keeps a named build under ``<root>/builds/<variant>/`` next to the official one, with the same hash check,
start check and atomic switch. The adapter starts each model with the binary of its build and turns the profile's
allow-listed options into flags. No test downloads anything: the network is an injected ``fetch``.
"""
import asyncio
import hashlib
import json
import sys
import zipfile
from pathlib import Path

import httpx
import pytest
from hypothesis import given, settings, strategies as st

from cli.gpu_only import assert_gpu_only_args
from cli.model_push import ModelOperations
from runtimes import llamacpp_install as li
from runtimes import llamacpp_setup as setup
from runtimes.base import RuntimeInfo
from runtimes.llamacpp import LlamaCppAdapter, LlamaLoadPlan
from runtimes.llamacpp_args import (
    FORBIDDEN_OPTIONS,
    OPTION_SPECS,
    InvalidOptions,
    build_llama_server_args,
    clean_options,
    context_cap,
    option_args,
)

sys.path.insert(0, str(Path(__file__).parent))
from test_llamacpp_model_management import REFERENCE, WIRE, make_adapter, make_agent  # noqa: E402,F401
from test_llamacpp_adapter import FakeProc  # noqa: E402

VARIANT = "loyal-explicit-post"


def _zip(path: Path, members: dict[str, bytes]) -> bytes:
    with zipfile.ZipFile(path, "w") as zf:
        for name, data in members.items():
            zf.writestr(name, data)
    return path.read_bytes()


def _pin_file(tmp_path: Path, sha: str | None = None) -> tuple[Path, dict[str, bytes]]:
    """A pin file with the official build and one variant for ``windows-cuda13`` only."""
    variant_zip = _zip(tmp_path / "v.zip", {"bin/llama-server.exe": b"variant"})
    official_zip = _zip(tmp_path / "o.zip", {"bin/llama-server.exe": b"official"})
    data = {
        "tag": "b1", "base_url": "https://example.org/dl",
        "assets": {"windows-cuda13": [{"name": "o.zip", "sha256": hashlib.sha256(official_zip).hexdigest()}]},
        "variants": {
            VARIANT: {
                "tag": "llamacpp-loyal-explicit-post-1f1e6cb", "base_url": "https://example.org/rel",
                "assets": {"windows-cuda13": [{
                    "name": "v.zip", "url": "https://example.org/rel/v.zip", "sha256": sha or hashlib.sha256(variant_zip).hexdigest(),
                }]},
            }
        },
    }
    path = tmp_path / "pin.json"
    path.write_text(json.dumps(data), encoding="utf-8")
    return path, {"o.zip": official_zip, "v.zip": variant_zip}


def _install(tmp_path, root, variant, files, pin_path, **kw):
    urls = []

    def fetch(url, dest):
        urls.append(url)
        dest.write_bytes(files[url.rsplit("/", 1)[-1]])

    found = setup.install_llamacpp(
        root, fetch=fetch, start_check=lambda d: setup.find_server(d) is not None, driver="621.47", system="windows",
        variant=variant, pin_path=pin_path, **kw,
    )
    return found, urls


# --- installer ----------------------------------------------------------------------------------------------


def test_a_named_build_installs_side_by_side_and_leaves_the_official_build_alone(tmp_path):
    pin_path, files = _pin_file(tmp_path)
    root = tmp_path / "llamacpp"
    official, _ = _install(tmp_path, root, None, files, pin_path)
    named, urls = _install(tmp_path, root, VARIANT, files, pin_path)
    assert urls == ["https://example.org/rel/v.zip"]  # the explicit URL of the asset
    assert li.get_current(root) == official and official.parent == root / "versions"
    assert li.get_current(root / "builds" / VARIANT) == named and named.parent == root / "builds" / VARIANT / "versions"
    assert (setup.find_server(official)).read_bytes() == b"official" and (setup.find_server(named)).read_bytes() == b"variant"
    builds = li.installed_builds(root)
    assert [b["variant"] for b in builds] == ["official", VARIANT]
    assert builds[1]["version"] == "llamacpp-loyal-explicit-post-1f1e6cb-windows-cuda13" and builds[1]["commit"] == "1f1e6cb"
    assert li.installed_builds(tmp_path / "empty") == []


def test_the_named_build_is_hash_checked_and_a_mismatch_leaves_nothing(tmp_path):
    pin_path, files = _pin_file(tmp_path, sha="0" * 64)
    root = tmp_path / "llamacpp"
    with pytest.raises(li.HashMismatchError) as caught:
        _install(tmp_path, root, VARIANT, files, pin_path)
    assert caught.value.code == "llamacpp_hash_mismatch"
    assert li.get_current(root / "builds" / VARIANT) is None
    assert not (root / "builds" / VARIANT / "downloads" / "v.zip").exists()


def test_an_unknown_or_unsafe_variant_is_refused_before_any_download(tmp_path):
    pin_path, files = _pin_file(tmp_path)
    for name in ("no-such-build", "../escape", "UPPER"):
        with pytest.raises(li.UnknownVariantError) as caught:
            _install(tmp_path, tmp_path / "llamacpp", name, files, pin_path)
        assert caught.value.code == "llamacpp_variant_unknown"
    assert not (tmp_path / "llamacpp").exists()  # nothing was created


def test_a_variant_without_an_asset_for_this_system_is_refused_with_its_code(tmp_path):
    pin_path, files = _pin_file(tmp_path)
    fetched = []
    with pytest.raises(li.VariantUnsupportedError) as caught:
        setup.install_llamacpp(
            tmp_path / "llamacpp", fetch=lambda u, d: fetched.append(u), start_check=lambda d: True, driver="551.61",
            system="linux", variant=VARIANT, pin_path=pin_path,
        )
    assert caught.value.code == "llamacpp_variant_unsupported" and fetched == []


def test_the_real_pin_file_names_the_loyal_variant_with_hashes():
    pin = li.load_variant_pin(VARIANT)
    assert pin.tag and set(pin.assets) == {"linux-cuda12", "linux-cuda13", "windows-cuda12", "windows-cuda13"}
    assert all(li.is_hash_set(a.sha256) and a.url.startswith("https://") for items in pin.assets.values() for a in items)


def test_the_cli_installs_a_named_build(tmp_path, monkeypatch, capsys):
    from cli import commands

    seen = {}

    def fake_install(root, **kw):
        seen.update(root=root, **kw)
        return root / "builds" / kw["variant"] / "versions" / "v1"

    monkeypatch.setattr(setup, "install_llamacpp", fake_install)
    args = commands.build_parser().parse_args(["runtime", "install", "llamacpp", "--variant", VARIANT, "--root", str(tmp_path)])
    assert args.func(args) == 0 and seen["variant"] == VARIANT
    assert VARIANT in capsys.readouterr().out


def test_the_cli_reports_the_code_of_a_refused_build(tmp_path, monkeypatch, capsys):
    from cli import commands

    def refuse(root, **kw):
        raise li.UnknownVariantError("unknown llama.cpp variant: x")

    monkeypatch.setattr(setup, "install_llamacpp", refuse)
    args = commands.build_parser().parse_args(["runtime", "install", "llamacpp", "--variant", "x", "--root", str(tmp_path)])
    assert args.func(args) != 0
    captured = capsys.readouterr()
    assert "llamacpp_variant_unknown" in captured.err + captured.out


# --- options -> flags ---------------------------------------------------------------------------------------


FULL = {
    "ctx_size": 32768, "reasoning_format": "deepseek", "jinja": True, "flash_attn": "on", "temp": 0.6, "top_p": 0.95,
    "top_k": 20, "min_p": 0.0, "presence_penalty": 1.5, "repeat_penalty": 1.0, "cache_type_k": "q8_0", "cache_type_v": "q8_0",
}


def test_every_option_maps_to_a_flag_except_the_context_cap():
    args = option_args(FULL)
    assert "--ctx-size" not in args and context_cap(FULL) == 32768
    assert args[args.index("--reasoning-format") + 1] == "deepseek" and "--jinja" in args
    assert args[args.index("--flash-attn") + 1] == "on" and args[args.index("--temp") + 1] == "0.6"
    assert args[args.index("--cache-type-k") + 1] == "q8_0" and args[args.index("--presence-penalty") + 1] == "1.5"
    assert option_args({"jinja": False}) == ["--no-jinja"] and option_args(None) == []
    assert set(FULL) == set(OPTION_SPECS)


@pytest.mark.parametrize(
    "bad",
    [
        {"--cpu-moe": True}, {"n_gpu_layers": 0}, {"model": "x.gguf"}, {"host": "0.0.0.0"}, {"temp": 99}, {"top_p": -0.1},
        {"top_k": 1.5}, {"temp": True}, {"temp": float("nan")}, {"jinja": "yes"}, {"flash_attn": "maybe"},
        {"reasoning_format": "--n-cpu-moe"}, {"cache_type_k": "q5_0"}, {"ctx_size": 100}, {1: 2}, ["temp"],
    ],
)
def test_an_option_outside_the_allow_list_or_range_is_refused(bad):
    with pytest.raises(InvalidOptions) as caught:
        option_args(bad)
    assert caught.value.code == "llamacpp_options_invalid"


def test_the_arguments_with_every_option_stay_gpu_only_and_loopback():
    args = build_llama_server_args("m.gguf", 8081, "k", 4096, 1, FULL)
    assert_gpu_only_args(args)
    assert args[args.index("--host") + 1] == "127.0.0.1" and args[args.index("--n-gpu-layers") + 1] == "999"
    assert not FORBIDDEN_OPTIONS & set(args)


@settings(max_examples=60, deadline=None)
@given(
    st.fixed_dictionaries({}, optional={
        "reasoning_format": st.sampled_from(OPTION_SPECS["reasoning_format"][1]), "jinja": st.booleans(),
        "flash_attn": st.sampled_from(OPTION_SPECS["flash_attn"][1]), "temp": st.floats(0, 5), "top_p": st.floats(0, 1),
        "top_k": st.integers(0, 1000), "min_p": st.floats(0, 1), "presence_penalty": st.floats(-2, 2),
        "repeat_penalty": st.floats(0, 3), "cache_type_k": st.sampled_from(OPTION_SPECS["cache_type_k"][1]),
        "cache_type_v": st.sampled_from(OPTION_SPECS["cache_type_v"][1]), "ctx_size": st.integers(512, 1_048_576),
    })
)
def test_any_allowed_options_keep_the_arguments_gpu_only(options):
    """**Validates: Requirements 16.3**"""
    assert clean_options(options) == options
    args = build_llama_server_args("m.gguf", 8081, "k", 4096, 1, options)
    assert_gpu_only_args(args)
    assert not FORBIDDEN_OPTIONS & {a.split("=", 1)[0] for a in args}


# --- the adapter starts each model with its build -----------------------------------------------------------


def _adapter(tmp_path, installer=None):
    root = tmp_path / "llamacpp"
    for base in (root, root / "builds" / VARIANT):
        version = base / "versions" / ("b1-windows-cuda13" if base == root else "tag-1f1e6cb-windows-cuda13")
        version.mkdir(parents=True)
        (version / "llama-server.exe").write_bytes(b"x")
        (base / "current").write_text(version.name, encoding="utf-8")
    model = tmp_path / "m.gguf"
    model.write_bytes(b"0" * 100)
    commands, ports = [], iter(range(42000, 42010))

    def spawn(command):
        commands.append(command)
        return FakeProc(500 + len(commands))

    adapter = LlamaCppAdapter(
        root, spawn=spawn, http=lambda: httpx.AsyncClient(transport=httpx.MockTransport(lambda r: httpx.Response(200, json={}))),
        pick_port=lambda: next(ports), make_key=lambda: "key", sleep=lambda s: asyncio.sleep(0),
        build_installer=installer or (lambda r, v: (_ for _ in ()).throw(AssertionError("no install expected"))),
    )
    return adapter, commands, LlamaLoadPlan(str(model), 4096, 1)


def test_a_model_starts_with_the_binary_of_its_build_and_its_options(tmp_path):
    adapter, commands, plan = _adapter(tmp_path)
    adapter.set_profile("plain", None, None)
    adapter.set_profile("named", VARIANT, {"reasoning_format": "deepseek", "temp": 0.6, "ctx_size": 8192})
    asyncio.run(adapter.load("plain", plan))
    asyncio.run(adapter.load("named", plan))
    plain, named = commands
    assert "builds" not in Path(plain[0]).parts
    assert "builds" in Path(named[0]).parts and VARIANT in Path(named[0]).parts
    assert "--reasoning-format" not in plain and named[named.index("--reasoning-format") + 1] == "deepseek"
    assert named[named.index("--ctx-size") + 1] == "4096"  # the plan sets the context, the option only caps it
    assert_gpu_only_args(plain[1:])
    assert_gpu_only_args(named[1:])
    assert [b["variant"] for b in adapter.builds()] == ["official", VARIANT]


def test_a_changed_profile_restarts_the_model_with_the_new_build(tmp_path):
    adapter, commands, plan = _adapter(tmp_path)
    asyncio.run(adapter.load("m", plan))
    asyncio.run(adapter.load("m", plan))
    assert len(commands) == 1  # same build, same options: the running server is kept
    adapter.set_profile("m", VARIANT, None)
    asyncio.run(adapter.load("m", plan))
    assert len(commands) == 2 and VARIANT in Path(commands[1][0]).parts


def test_a_profile_with_a_bad_option_never_starts_a_process(tmp_path):
    adapter, commands, plan = _adapter(tmp_path)
    with pytest.raises(InvalidOptions):
        adapter.set_profile("m", None, {"n_cpu_moe": 3})
    with pytest.raises(li.InstallError):
        adapter.set_profile("m", "../../etc", None)
    assert commands == []


def test_a_missing_build_is_installed_on_demand_once(tmp_path):
    calls = []

    def installer(root, variant):
        calls.append(variant)
        version = root / "builds" / variant / "versions" / "v1"
        version.mkdir(parents=True)
        (version / "llama-server.exe").write_bytes(b"x")
        (root / "builds" / variant / "current").write_text("v1", encoding="utf-8")
        return version

    adapter, _, _ = _adapter(tmp_path, installer)
    asyncio.run(adapter.ensure_build(VARIANT))  # already installed: nothing to do
    asyncio.run(adapter.ensure_build(None))
    asyncio.run(adapter.ensure_build("other-build"))
    asyncio.run(adapter.ensure_build("other-build"))
    assert calls == ["other-build"]
    assert "other-build" in {b["variant"] for b in adapter.builds()}


def test_discovery_reports_each_build_with_version_and_commit(tmp_path):
    adapter, _, _ = _adapter(tmp_path)
    info = asyncio.run(adapter.discover())
    assert info.version == "b1-windows-cuda13"
    named = next(b for b in info.builds if b["variant"] == VARIANT)
    assert named["version"] == "tag-1f1e6cb-windows-cuda13" and named["commit"] == "1f1e6cb"
    assert info.to_hello()["builds"] == [dict(b) for b in info.builds]
    assert "builds" not in RuntimeInfo("x").to_hello()


# --- agent: allocation and push carry the fields ------------------------------------------------------------


class _Spy(LlamaCppAdapter):
    def __init__(self, *a, **kw):
        super().__init__(*a, **kw)
        self.ensured = []

    async def ensure_build(self, build):
        self.ensured.append(build)
        if build == "missing":
            raise li.UnknownVariantError("unknown llama.cpp variant: missing")


def _spy(tmp_path):
    adapter, fake = make_adapter(tmp_path)
    spy = _Spy(adapter.root, fetcher=adapter.fetcher)
    return spy


def test_an_allocation_with_a_build_and_options_applies_them_and_caps_the_context(tmp_path):
    adapter = _spy(tmp_path)
    agent = make_agent(adapter)
    agent._context_ceiling, agent._min_context = 65536, 1024
    agent._allocation_artifacts = {REFERENCE: WIRE}
    agent._allocation_llamacpp = {REFERENCE: (VARIANT, {"ctx_size": 2048, "reasoning_format": "none"})}
    outcome = asyncio.run(agent._ensure_model(REFERENCE, {}))
    assert outcome["status"] == "ready"
    assert adapter.ensured == [VARIANT]
    assert adapter.profile_for(REFERENCE) == (VARIANT, {"ctx_size": 2048, "reasoning_format": "none"})
    assert adapter.plan_for(REFERENCE).context <= 2048


def test_the_allocation_message_fields_reach_the_agent(tmp_path):
    adapter = _spy(tmp_path)
    agent = make_agent(adapter)

    class Ws:
        sent = []

        async def send(self, text):
            self.sent.append(json.loads(text))

    async def run():
        agent._registry.refresh = lambda: None
        await agent._apply_allocation(Ws(), {"managed": True, "models": [
            {"model": REFERENCE, "artifact": WIRE, "llamacpp_build": VARIANT, "llamacpp_options": {"temp": 0.7}}]})

    asyncio.run(run())
    assert agent._allocation_llamacpp == {REFERENCE: (VARIANT, {"temp": 0.7})}


@pytest.mark.parametrize(
    ("build", "options", "code"),
    [("missing", None, "llamacpp_variant_unknown"), (None, {"n_cpu_moe": 2}, "llamacpp_options_invalid")],
)
def test_an_allocation_with_an_unknown_build_or_a_bad_option_fails_with_a_code(tmp_path, build, options, code):
    adapter = _spy(tmp_path)
    agent = make_agent(adapter)
    agent._allocation_artifacts = {REFERENCE: WIRE}
    agent._allocation_llamacpp = {REFERENCE: (build, options)}
    outcome = asyncio.run(agent._ensure_model(REFERENCE, {}))
    assert (outcome["status"], outcome["code"]) == ("failed", code)


def test_a_push_with_a_build_installs_it_and_a_bad_one_fails_the_push(tmp_path):
    adapter = _spy(tmp_path)
    sent = []

    async def send(_ws, message):
        sent.append(message)

    ops = ModelOperations(
        ollama_url="http://127.0.0.1:9", send=send, pull_lock=asyncio.Lock(), is_busy=lambda m: False,
        is_allocated=lambda m: False, llama=lambda: adapter, progress_interval=0.01,
    )

    async def push(message):
        await ops.start_push(None, message)
        await ops._push[1]

    asyncio.run(push({"type": "model_push", "model": REFERENCE, "artifact": WIRE, "llamacpp_build": VARIANT, "llamacpp_options": {"top_k": 40}}))
    assert adapter.ensured == [VARIANT] and adapter.profile_for(REFERENCE)[1] == {"top_k": 40}
    asyncio.run(push({"type": "model_push", "model": REFERENCE, "artifact": WIRE, "llamacpp_build": "missing"}))
    result = [m for m in sent if m["type"] == "model_push_result"][-1]
    assert (result["status"], result["code"]) == ("failed", "llamacpp_variant_unknown")
