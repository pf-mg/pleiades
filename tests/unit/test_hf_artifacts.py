"""Hugging Face GGUF artifacts on the Gateway: the resolver (a fake API), the push that sends the resolved hash and size to
the worker, the stored record, and the allocation message. Nothing reaches the network."""
from __future__ import annotations

import asyncio
from typing import Any, Mapping

import pytest

from server.governance.allocation import ACTIVE, Allocation, AllocationService, MemoryAllocationStore
from server.workers import protocol as proto
from server.workers.hf_artifacts import (
    HfResolveError,
    HfResolver,
    MemoryArtifactStore,
    parse_hf_reference,
)
from server.workers.model_push import ModelPushService, PushError, PushSettings

from test_model_push_service import ADMIN, CAPS, GIB, Env, FakeTransport, hardware, reader, run

REV = "b" * 40
SHA_Q4 = "1" * 64
SHA_Q8 = "2" * 64
REFERENCE = "hf.co/acme/tiny-gguf:Q4_K_M"
Q4 = {"type": "file", "path": "tiny-Q4_K_M.gguf", "size": 1000, "lfs": {"oid": SHA_Q4, "size": 5_000_000_000}}
Q8 = {"type": "file", "path": "tiny-Q8_0.gguf", "size": 1000, "lfs": {"oid": SHA_Q8, "size": 9_000_000_000}}
README = {"type": "file", "path": "README.md", "size": 12}


class FakeHfApi:
    def __init__(self, tree, sha=REV):
        self.tree, self.sha, self.calls = tree, sha, []

    async def __call__(self, url: str, headers: Mapping[str, str]) -> Any:
        self.calls.append((url, dict(headers)))
        if "/revision/" in url:
            return {"sha": self.sha}
        assert "/tree/" in url
        return self.tree


def resolver(tree=None, token=None, **kw):
    api = FakeHfApi([README, Q4, Q8] if tree is None else tree, **kw)
    return HfResolver(api, token=token), api


def resolve(ref, revision=REV, **kw):
    res, api = resolver(**kw)  # ``token`` and ``sha`` are passed on
    return run(res.resolve(ref, revision)), api


def refused_code(ref, revision=REV, **kw):
    res, _ = resolver(**kw)
    with pytest.raises(HfResolveError) as caught:
        run(res.resolve(ref, revision))
    return caught.value.code


def test_the_reference_forms():
    assert parse_hf_reference("hf.co/acme/tiny-gguf:Q4_K_M") == parse_hf_reference("huggingface.co/acme/tiny-gguf:Q4_K_M")
    assert parse_hf_reference("hf.co/acme/tiny-gguf").selector is None
    assert parse_hf_reference("hf.co/acme/../x") is None and parse_hf_reference("llama3:8b") is None


def test_a_quantization_resolves_to_the_file_hash_and_size():
    artifact, api = resolve(REFERENCE)
    assert (artifact.owner, artifact.repo, artifact.revision, artifact.file) == ("acme", "tiny-gguf", REV, "tiny-Q4_K_M.gguf")
    assert (artifact.sha256, artifact.size) == (SHA_Q4, 5_000_000_000)
    assert artifact.to_wire()["sha256"] == SHA_Q4
    assert all(url.startswith("https://huggingface.co/api/models/acme/tiny-gguf/") for url, _ in api.calls)


def test_an_exact_file_name_resolves():
    assert resolve("hf.co/acme/tiny-gguf:tiny-Q8_0.gguf")[0].sha256 == SHA_Q8


@pytest.mark.parametrize(
    ("ref", "tree", "revision", "api_sha", "code"),
    [
        ("hf.co/acme/tiny-gguf", None, REV, REV, "hf_file_ambiguous"),  # two GGUF files and no selector
        ("hf.co/acme/tiny-gguf:Q5_K_M", None, REV, REV, "model_not_found"),
        ("hf.co/acme/tiny-gguf:Q4_K_M", None, "main", REV, "invalid_revision"),
        ("hf.co/acme/tiny-gguf:Q4_K_M", None, REV, "c" * 40, "invalid_revision"),  # the API did not confirm this commit
        ("hf.co/acme/tiny-gguf:Q4_K_M", [{"type": "file", "path": "tiny-Q4_K_M.gguf", "size": 5}], REV, REV, "hf_hash_unavailable"),
        ("hf.co/acme/tiny-gguf:Q4_K_M", [{**Q4, "path": "t-Q4_K_M-00001-of-00002.gguf"}], REV, REV, "hf_file_ambiguous"),
        ("llama3:8b", None, REV, REV, "invalid_model_reference"),
    ],
)
def test_a_file_that_cannot_be_checked_is_refused(ref, tree, revision, api_sha, code):
    assert refused_code(ref, revision, tree=tree, sha=api_sha) == code


def test_the_token_goes_to_the_api_only_when_set():
    _, api = resolve(REFERENCE, token="hf_secret")
    assert api.calls[0][1]["Authorization"] == "Bearer hf_secret"
    _, plain = resolve(REFERENCE)
    assert "Authorization" not in plain.calls[0][1]


# --- the service --------------------------------------------------------------------------------------


class ArtifactTransport(FakeTransport):
    async def send_model_push(self, worker_id, model, mirror=None, artifact=None) -> bool:
        self.sent.append(("push", worker_id, model, mirror, artifact))
        return self.accept


def hf_env(tree=None, disk=200 * GIB):
    env = Env()
    env.transport = ArtifactTransport(runtimes=frozenset({"ollama", "llamacpp"}))
    env.workers.add(
        hardware=hardware(disk=disk), security={"runtimes": {"ollama": {"ok": True}, "llamacpp": {"ok": True}}}
    )
    res, _ = resolver(tree)
    store = MemoryArtifactStore()
    env.service = ModelPushService(
        env.workers, env.ops, env.transport, reader(), env.catalog, env.allocation_store,
        settings=PushSettings(storage_reserve_bytes=10 * GIB), audit=env.audit, clock=env.clock, hf=res, artifacts=store,
    )
    return env, store


def test_a_push_sends_the_resolved_hash_and_size_and_stores_them():
    env, store = hf_env()
    outcome = run(env.service.push("w1", REFERENCE, (), actor=ADMIN, revision=REV))
    assert outcome.status == "started"
    kind, worker, model, _mirror, artifact = env.transport.sent[-1]
    assert (kind, worker, model) == ("push", "w1", REFERENCE)
    assert artifact == {"owner": "acme", "repo": "tiny-gguf", "revision": REV, "file": "tiny-Q4_K_M.gguf", "sha256": SHA_Q4, "size": 5_000_000_000}
    assert run(store.get(REFERENCE)).sha256 == SHA_Q4
    requested = next(e for e in env.audit.events if e.action == "worker.model_push_requested")
    assert requested.details["revision"] == REV and requested.details["sha256"] == SHA_Q4


def test_a_push_without_a_commit_id_is_refused_before_anything_is_sent():
    env, _ = hf_env()
    for revision in (None, "main", "abc"):
        with pytest.raises(PushError) as caught:
            run(env.service.push("w1", REFERENCE, (), actor=ADMIN, revision=revision))
        assert caught.value.code == "invalid_revision"
    assert env.transport.sent == []


def test_the_size_of_the_file_counts_in_the_disk_check():
    env, _ = hf_env(disk=5_000_000_000 + 10 * GIB - 1)  # the file plus the reserve does not fit by one byte
    with pytest.raises(PushError) as caught:
        run(env.service.push("w1", REFERENCE, (), actor=ADMIN, revision=REV))
    assert caught.value.code == "insufficient_disk"


def test_a_push_sent_again_after_a_reconnection_carries_the_stored_artifact():
    env, _ = hf_env()
    run(env.service.push("w1", REFERENCE, (), actor=ADMIN, revision=REV))
    run(env.service.on_worker_disconnected("w1"))
    run(env.service.on_worker_connected("w1"))
    pushes = [m for m in env.transport.sent if m[0] == "push"]
    assert len(pushes) == 2 and pushes[1][4]["sha256"] == SHA_Q4


def test_the_model_push_message_carries_the_artifact_only_when_there_is_one():
    assert "artifact" not in proto.model_push_message("qwen3:8b", None)
    message = proto.model_push_message(REFERENCE, None, {"sha256": SHA_Q4})
    assert message["artifact"] == {"sha256": SHA_Q4}


def test_the_allocation_message_carries_the_approved_artifact_of_a_hugging_face_model():
    env, store = hf_env()
    run(env.service.approve_artifact(REFERENCE, REV, actor=ADMIN))
    rows = MemoryAllocationStore()
    run(rows.replace("w1", [Allocation("w1", REFERENCE, ADMIN, ACTIVE, "llamacpp"), Allocation("w1", "qwen3:8b", ADMIN, ACTIVE, "")]))
    body = run(AllocationService(env.catalog, None, rows, env.audit, artifacts=store).worker_body("w1"))
    by_model = {m["model"]: m for m in body["models"]}
    assert by_model[REFERENCE]["artifact"]["sha256"] == SHA_Q4 and by_model[REFERENCE]["runtime"] == "llamacpp"
    assert "artifact" not in by_model["qwen3:8b"]


class PagedApi:
    """A tree split in pages: each page links to the next one with a cursor."""
    def __init__(self, pages, next_host="https://huggingface.co"):
        self.pages, self.host, self.urls = pages, next_host, []
    async def __call__(self, url, headers):
        from server.workers.hf_artifacts import Page
        self.urls.append(url)
        if "/revision/" in url:
            return {"sha": REV}
        index = int(url.split("cursor=")[1]) if "cursor=" in url else 0
        more = f"{self.host}/api/models/acme/tiny-gguf/tree/{REV}?recursive=true&cursor={index + 1}" if index + 1 < len(self.pages) else None
        return Page(self.pages[index], more)


def test_the_tree_is_followed_page_by_page_until_the_file_is_found():
    api = PagedApi([[README], [Q8], [Q4], [README]])
    artifact = run(HfResolver(api).resolve("hf.co/acme/tiny-gguf:tiny-Q4_K_M.gguf", REV))
    assert artifact.sha256 == SHA_Q4
    assert sum("/tree/" in u for u in api.urls) == 3  # it stops at the page that holds the file


def test_a_quantization_reads_every_page_so_a_second_match_is_ambiguous():
    api = PagedApi([[Q4], [{**Q4, "path": "other/tiny-Q4_K_M.gguf"}]])
    with pytest.raises(HfResolveError) as caught:
        run(HfResolver(api).resolve(REFERENCE, REV))
    assert caught.value.code == "hf_file_ambiguous"


def test_a_cursor_that_leaves_the_api_host_is_not_followed():
    api = PagedApi([[README], [Q4]], next_host="https://evil.invalid")
    with pytest.raises(HfResolveError) as caught:
        run(HfResolver(api).resolve(REFERENCE, REV))
    assert caught.value.code == "registry_unreachable"


def test_the_disk_check_uses_the_figure_of_the_runtime_that_stores_the_model():
    env, _ = hf_env(disk=500 * GIB)  # the Ollama volume is large, the llama.cpp one is not
    hw = hardware(disk=500 * GIB)
    hw["disk_free_by_runtime"] = {"ollama": 500 * GIB, "llamacpp": 5_000_000_000 + 10 * GIB - 1}
    env.workers.add(hardware=hw, security={"runtimes": {"ollama": {"ok": True}, "llamacpp": {"ok": True}}})
    result = run(env.service.preflight("w1", REFERENCE, (), for_push=True, revision=REV))
    assert result.code == "insufficient_disk" and result.disk_free_bytes == 5_000_000_000 + 10 * GIB - 1
    hw["disk_free_by_runtime"]["llamacpp"] += 1
    env.workers.add(hardware=hw, security={"runtimes": {"ollama": {"ok": True}, "llamacpp": {"ok": True}}})
    assert run(env.service.preflight("w1", REFERENCE, (), for_push=True, revision=REV)).code is None


def test_an_older_worker_without_per_runtime_figures_keeps_the_single_disk_figure():
    env, _ = hf_env(disk=12 * GIB)
    result = run(env.service.preflight("w1", REFERENCE, (), for_push=True, revision=REV))
    assert result.code == "insufficient_disk" and result.disk_free_bytes == 12 * GIB
