"""The llama.cpp build and server defaults of a model profile on the Gateway (spec distributed-inference-workers, task 16.3):
validation against the Worker pin file and the allow-list, the admin route, and the push and allocation messages."""
from __future__ import annotations

import pytest

from server.governance import llamacpp_options as lo
from server.governance.allocation import ACTIVE, Allocation, AllocationService, MemoryAllocationStore
from server.governance.catalog import CatalogService, InvalidCatalogInput, MemoryCatalogStore, ModelProfile
from server.workers import protocol as proto
from test_hf_artifacts import ADMIN, REFERENCE, REV, SHA_Q4, hf_env, run

BUILD = "loyal-explicit-post"
OPTIONS = {"ctx_size": 32768, "reasoning_format": "deepseek", "jinja": True, "temp": 0.6, "cache_type_k": "q8_0"}


def test_the_gateway_knows_the_builds_of_the_pin_file_it_ships():
    assert BUILD in lo.known_builds()
    assert lo.validate_build(None) is None and lo.validate_build("  ") is None and lo.validate_build(BUILD) == BUILD


@pytest.mark.parametrize("bad", ["no-such-build", "../x", "Loyal", 5, ["a"]])
def test_an_unknown_build_is_refused(bad):
    with pytest.raises(lo.InvalidLlamacppSettings):
        lo.validate_build(bad)


def test_the_allow_list_is_the_same_as_the_workers():
    from worker.runtimes import llamacpp_args

    assert dict(lo.OPTION_SPECS) == llamacpp_args.OPTION_SPECS


@pytest.mark.parametrize(
    "bad",
    [{"n_cpu_moe": 1}, {"--cpu-moe": True}, {"temp": 6}, {"top_p": 1.5}, {"top_k": 0.5}, {"jinja": 1}, {"flash_attn": "x"},
     {"reasoning_format": "think"}, {"cache_type_v": "q5_1"}, {"ctx_size": 10}, {"temp": True}, {"temp": float("inf")}, "temp"],
)
def test_an_option_outside_the_allow_list_or_range_is_refused(bad):
    with pytest.raises(lo.InvalidLlamacppSettings):
        lo.validate_options(bad)


def test_valid_options_are_kept_with_their_types():
    assert lo.validate_options(OPTIONS) == OPTIONS and lo.validate_options(None) == {}
    assert isinstance(lo.validate_options({"top_k": 20.0})["top_k"], int)


def test_the_catalog_validates_and_keeps_the_build_and_options():
    catalog = CatalogService(MemoryCatalogStore())
    saved = run(catalog.save_profile(ModelProfile("m", ADMIN, llamacpp_build=BUILD, llamacpp_options=OPTIONS), actor=ADMIN))
    assert (saved.llamacpp_build, dict(saved.llamacpp_options)) == (BUILD, OPTIONS)
    assert run(catalog.save_profile(ModelProfile("plain", ADMIN), actor=ADMIN)).llamacpp_build is None
    for profile in (ModelProfile("x", ADMIN, llamacpp_build="nope"), ModelProfile("x", ADMIN, llamacpp_options={"bad": 1})):
        with pytest.raises(InvalidCatalogInput):
            run(catalog.save_profile(profile, actor=ADMIN))


def test_the_admin_route_saves_returns_and_refuses():
    from test_admin_panel_routes import make_client

    client, *_ = make_client()
    body = {"model": "llama3:8b", "tier": 2, "llamacpp_build": BUILD, "llamacpp_options": OPTIONS}
    saved = client.put("/pleiades/admin/models/profile", json=body)
    assert saved.status_code == 200 and saved.json()["llamacpp_build"] == BUILD and saved.json()["llamacpp_options"] == OPTIONS
    bad_build = client.put("/pleiades/admin/models/profile", json={**body, "llamacpp_build": "nope"})
    bad_option = client.put("/pleiades/admin/models/profile", json={**body, "llamacpp_options": {"n_cpu_moe": 1}})
    assert bad_build.status_code == 400 and bad_option.status_code == 400
    plain = client.put("/pleiades/admin/models/profile", json={"model": "other", "tier": 1}).json()
    assert plain["llamacpp_build"] is None and plain["llamacpp_options"] == {}
    settings = client.get("/pleiades/admin/models/llamacpp").json()
    assert BUILD in settings["builds"] and settings["options"]["temp"] == {"type": "float", "min": 0.0, "max": 5.0}
    assert settings["options"]["flash_attn"]["values"] == ["on", "off", "auto"] and settings["options"]["jinja"] == {"type": "bool"}


def test_the_push_message_carries_the_build_and_options_only_when_the_profile_sets_them():
    assert "llamacpp_build" not in proto.model_push_message(REFERENCE, None, {"sha256": SHA_Q4})
    message = proto.model_push_message(REFERENCE, None, {"sha256": SHA_Q4}, lo.wire_settings(BUILD, OPTIONS))
    assert message["llamacpp_build"] == BUILD and message["llamacpp_options"] == OPTIONS
    assert lo.wire_settings(None, {}) == {}


def test_a_push_of_a_gguf_model_sends_the_profile_settings():
    env, _ = hf_env()
    sent = []
    original = env.transport.send_model_push

    async def send(worker_id, model, mirror=None, artifact=None, llamacpp=None):
        sent.append(llamacpp)
        return await original(worker_id, model, mirror, artifact)

    env.transport.send_model_push = send
    run(env.service.push("w1", REFERENCE, (), actor=ADMIN, revision=REV))
    assert sent == [None]  # no profile: the official build, nothing extra
    run(env.catalog.save_profile(ModelProfile(REFERENCE, ADMIN, llamacpp_build=BUILD, llamacpp_options=OPTIONS), actor=ADMIN))
    run(env.service.on_worker_disconnected("w1"))
    run(env.service.on_worker_connected("w1"))
    assert sent[-1] == {"llamacpp_build": BUILD, "llamacpp_options": OPTIONS}


def test_the_allocation_message_carries_the_profile_settings_of_a_llamacpp_target_only():
    env, store = hf_env()
    run(env.service.approve_artifact(REFERENCE, REV, actor=ADMIN))
    run(env.catalog.save_profile(ModelProfile(REFERENCE, ADMIN, llamacpp_build=BUILD, llamacpp_options=OPTIONS), actor=ADMIN))
    run(env.catalog.save_profile(ModelProfile("qwen3:8b", ADMIN, llamacpp_options={"temp": 0.5}), actor=ADMIN))
    rows = MemoryAllocationStore()
    run(rows.replace("w1", [
        Allocation("w1", REFERENCE, ADMIN, ACTIVE, "llamacpp"),
        Allocation("w1", "qwen3:8b", ADMIN, ACTIVE, "ollama"),
    ]))
    body = run(AllocationService(env.catalog, None, rows, env.audit, artifacts=store).worker_body("w1"))
    by_model = {m["model"]: m for m in body["models"]}
    assert by_model[REFERENCE]["llamacpp_build"] == BUILD and by_model[REFERENCE]["llamacpp_options"] == OPTIONS
    assert "llamacpp_build" not in by_model["qwen3:8b"] and "llamacpp_options" not in by_model["qwen3:8b"]


def test_hello_reports_the_installed_builds_bounded():
    raw = [{"name": "llamacpp", "version": "b1", "builds": [
        {"variant": "official", "version": "b1-linux-cuda12", "commit": ""},
        {"variant": BUILD, "version": "t-1f1e6cb-linux-cuda12", "commit": "1f1e6cb", "extra": "dropped"},
        {"version": "no-variant"}, "junk", *({"variant": f"v{i}"} for i in range(20)),
    ]}]
    _, infos = proto.parse_runtimes(raw)
    builds = infos[0].builds
    assert len(builds) <= proto.MAX_BUILDS and dict(builds[1]) == {"variant": BUILD, "version": "t-1f1e6cb-linux-cuda12", "commit": "1f1e6cb"}
    assert proto.parse_runtimes([{"name": "llamacpp"}])[1][0].builds == ()
