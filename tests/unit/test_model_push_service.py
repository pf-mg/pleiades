"""``ModelPushService``: preflight, push, cancel, removal, and the refusal codes (spec worker-model-push-and-panel,
Requirements 2.1-2.14, 3.1-3.19, 5.1-5.8).

The registry is a mocked HTTP transport, the hub is a fake transport that records what is sent to the worker, and the
stores are the in-memory ones. Nothing is mocked inside the service.
"""
from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from datetime import datetime, timedelta, timezone
from typing import Optional

import httpx
import pytest

from server.audit import MemoryAuditLog
from server.governance.allocation import ACTIVE, Allocation, MemoryAllocationStore
from server.governance.catalog import CatalogService, MemoryCatalogStore, ModelEntry, ModelState
from server.workers import protocol as proto
from server.workers.model_operations import MemoryModelOperationStore
from server.workers.model_push import (
    ModelPushService,
    PushError,
    PushSettings,
    WorkerSnapshot,
    canonical_reference,
)
from server.workers.model_registry import MetadataCache, RegistryReader

GIB = 1024**3
CONFIG_DIGEST = "sha256:" + "a" * 64
ADMIN = "admin@example"
CAPS = frozenset(proto.REQUIRED_CAPABILITIES)
SECURITY = {"runtimes": {"ollama": {"ok": True, "issues": []}}}


def registry_handler(request: httpx.Request) -> httpx.Response:
    path = request.url.path
    if "/manifests/missing" in path:
        return httpx.Response(404)
    if "/manifests/down" in path:
        raise httpx.ConnectError("down")
    if "/manifests/" in path:
        size = 0 if "cloudy" in path else 5_000_000_000
        return httpx.Response(
            200,
            json={
                "config": {"digest": CONFIG_DIGEST, "size": 487},
                "layers": [{"mediaType": "application/vnd.ollama.image.model", "digest": "sha256:" + "b" * 64, "size": size}],
            },
        )
    return httpx.Response(200, json={"model_type": "8.2B", "file_type": "Q4_K_M"})


def reader(*, enabled: bool = True, mirror: Optional[str] = None) -> RegistryReader:
    return RegistryReader(
        httpx.AsyncClient(transport=httpx.MockTransport(registry_handler)), MetadataCache(), mirror=mirror, enabled=enabled
    )


def hardware(vram: float = 24.0, disk: Optional[int] = 200 * GIB) -> dict:
    gpus = [{"name": "GPU", "vram_total_gb": vram, "vram_free_gb": vram}] if vram else []
    body: dict = {"gpus": gpus}
    if disk is not None:
        body["disk_free_bytes"] = disk
    return body


class FakeWorkers:
    def __init__(self) -> None:
        self.rows: dict[str, WorkerSnapshot] = {}

    def add(self, worker_id: str = "w1", **fields) -> WorkerSnapshot:
        data = dict(
            id=worker_id, name=worker_id, state="online", owner_user_id=None, agent_version="2.0",
            capabilities=CAPS, hardware=hardware(), security=SECURITY,
        )  # fmt: skip
        data.update(fields)
        self.rows[worker_id] = WorkerSnapshot(**data)
        return self.rows[worker_id]

    async def snapshot(self, worker_id: str) -> Optional[WorkerSnapshot]:
        return self.rows.get(worker_id)


@dataclass
class FakeTransport:
    """What the hub offers a push: who is connected, what is installed, and a record of every message sent."""

    connected: set = field(default_factory=lambda: {"w1"})
    runtimes: frozenset = frozenset({"ollama"})
    installed: Optional[frozenset] = frozenset()
    sent: list = field(default_factory=list)
    accept: bool = True

    def is_connected(self, worker_id: str) -> bool:
        return worker_id in self.connected

    def runtimes_of(self, worker_id: str) -> frozenset:
        return self.runtimes if worker_id in self.connected else frozenset()

    def installed_models(self, worker_id: str) -> Optional[frozenset]:
        return self.installed

    async def send_model_push(self, worker_id, model, mirror=None) -> bool:
        self.sent.append(("push", worker_id, model, mirror))
        return self.accept

    async def send_model_push_cancel(self, worker_id, model) -> bool:
        self.sent.append(("cancel", worker_id, model))
        return self.accept

    async def send_model_remove(self, worker_id, model) -> bool:
        self.sent.append(("remove", worker_id, model))
        return self.accept


class Clock:
    def __init__(self) -> None:
        self.now = datetime(2030, 1, 1, tzinfo=timezone.utc)

    def __call__(self) -> datetime:
        return self.now

    def advance(self, **kwargs) -> None:
        self.now += timedelta(**kwargs)


class Env:
    def __init__(self, *, registry: Optional[RegistryReader] = None) -> None:
        self.workers = FakeWorkers()
        self.workers.add()
        self.transport = FakeTransport()
        self.ops = MemoryModelOperationStore()
        self.audit = MemoryAuditLog()
        self.clock = Clock()
        self.catalog_store = MemoryCatalogStore()
        self.catalog = CatalogService(self.catalog_store, self.audit)
        self.allocation_store = MemoryAllocationStore()
        self.service = ModelPushService(
            self.workers, self.ops, self.transport, registry or reader(), self.catalog, self.allocation_store,
            settings=PushSettings(storage_reserve_bytes=10 * GIB), audit=self.audit, clock=self.clock,
        )  # fmt: skip

    def block(self, model: str, state: ModelState = ModelState.BLOCKED) -> None:
        run(self.catalog_store.insert_model_if_absent(ModelEntry(model, state, "admin", reason="no")))

    def actions(self) -> list[str]:
        return [e.action for e in self.audit.events]


def run(coro):
    return asyncio.run(coro)


@pytest.fixture()
def env() -> Env:
    return Env()


def refused(env: Env, model: str, worker_id: str = "w1", overrides=()) -> PushError:
    with pytest.raises(PushError) as caught:
        run(env.service.push(worker_id, model, overrides, actor=ADMIN))
    return caught.value


# --- preflight verdicts -----------------------------------------------------------------------


def test_a_model_that_fits_is_accepted_with_every_figure_of_the_preview(env):
    result = run(env.service.preflight("w1", "qwen3:8b"))
    assert result.verdict == "accepted" and result.code is None and result.warnings == ()
    assert result.fit_status == "fits" and result.vram_source == "registry" and result.vram_gb > 0
    assert result.download_bytes > 5_000_000_000 and result.usable_gb == 24.0
    assert result.disk_free_bytes == 200 * GIB and result.storage_reserve_bytes == 10 * GIB
    body = result.body()
    assert body["vram"]["source"] == "registry" and "owner_user_id" not in body


def test_a_too_large_model_needs_an_override_and_nothing_is_sent_without_it(env):
    env.workers.add(hardware=hardware(vram=2.0))
    result = run(env.service.preflight("w1", "qwen3:8b"))
    assert result.verdict == "override_required" and result.pending_warnings == ("too_large",)
    error = refused(env, "qwen3:8b")
    assert error.code == "override_required" and error.details["warnings"] == ["too_large"]
    assert env.transport.sent == [] and run(env.ops.list_for("w1")) == [] and env.audit.events == []


def test_a_too_large_model_is_pushed_with_the_override_and_the_audit_keeps_the_warning(env):
    env.workers.add(hardware=hardware(vram=2.0))
    outcome = run(env.service.push("w1", "qwen3:8b", ["too_large"], actor=ADMIN, origin_ip="test-origin"))
    assert outcome.status == "started" and outcome.operation.state == "requested"
    assert outcome.operation.override is True and outcome.operation.warnings == ("too_large",)
    assert env.transport.sent == [("push", "w1", "qwen3:8b", None)]
    event = env.audit.events[0]
    assert event.action == "worker.model_push_requested" and event.actor == ADMIN
    assert event.details["warnings"] == ["too_large"] and event.details["override"] is True
    assert event.details["fit_status"] == "too_large" and event.details["vram_gb"] > 2.0


def test_no_gpu_and_unknown_vram_are_warnings_that_the_override_accepts(env):
    env.workers.add(hardware=hardware(vram=0))
    assert run(env.service.preflight("w1", "qwen3:8b")).pending_warnings == ("no_gpu",)
    env.workers.add(hardware=hardware(vram=24))
    unknown = Env(registry=reader(enabled=False))
    result = run(unknown.service.preflight("w1", "qwen3:8b"))
    assert result.verdict == "override_required" and result.pending_warnings == ("unknown_vram",)
    assert result.registry == "disabled" and result.vram_gb is None and result.vram_source == "unknown"
    started = run(unknown.service.push("w1", "qwen3:8b", ["unknown_vram"], actor=ADMIN))
    assert started.status == "started"


def test_an_unreachable_registry_takes_the_unknown_vram_path_and_a_missing_model_is_refused(env):
    down = run(env.service.preflight("w1", "m:down"))
    assert down.verdict == "override_required" and down.registry == "unreachable"
    assert run(env.service.preflight("w1", "m:down")).pending_warnings == ("unknown_vram",)
    missing = run(env.service.preflight("w1", "m:missing"))
    assert missing.verdict == "refused" and missing.code == "model_not_found"


@pytest.mark.parametrize("override", [(), ("too_large", "unknown_vram", "no_gpu")])
def test_insufficient_disk_and_unknown_disk_are_refused_whatever_the_override(env, override):
    env.workers.add(hardware=hardware(disk=12 * GIB))  # 5 GB download + 10 GB reserve > 12 GB
    error = refused(env, "qwen3:8b", overrides=override)
    assert error.code == "insufficient_disk"
    assert error.details["disk_free_bytes"] == 12 * GIB and error.details["storage_reserve_bytes"] == 10 * GIB
    env.workers.add(hardware=hardware(disk=None))
    assert refused(env, "qwen3:8b", overrides=override).code == "disk_unknown"
    rows = run(env.ops.list_for("w1"))
    assert {r.state for r in rows} == {"preflight_refused"} and {r.result_code for r in rows} == {"insufficient_disk", "disk_unknown"}
    assert env.transport.sent == []


@pytest.mark.parametrize("model", ["llama:cloud", "model-cloud", "cloudy:1b"])
def test_a_cloud_model_is_refused_whatever_the_override(env, model):
    assert refused(env, model, overrides=("too_large", "unknown_vram", "no_gpu")).code == "cloud_model"
    assert env.transport.sent == []


@pytest.mark.parametrize("state", [ModelState.BLOCKED, ModelState.UNAVAILABLE])
def test_a_model_the_catalog_forbids_is_refused(env, state):
    env.block("qwen3:8b", state)
    error = refused(env, "qwen3:8b")
    assert error.code == "model_not_allowed"


@pytest.mark.parametrize("model", ["", "Bad Name", "https://host/x", "a/b/c", "x..y", "x@sha256:abc", "a" * 201])
def test_an_invalid_reference_is_refused_and_the_registry_is_not_asked(model):
    calls: list = []

    def handler(request):
        calls.append(request.url)
        return registry_handler(request)

    env = Env(registry=RegistryReader(httpx.AsyncClient(transport=httpx.MockTransport(handler)), MetadataCache()))
    assert refused(env, model).code == "invalid_model_reference"
    assert calls == [] and env.transport.sent == []


def test_a_preview_exists_for_an_offline_worker_but_the_push_is_refused():
    env = Env()
    env.transport.connected.clear()
    preview = run(env.service.preflight("w1", "qwen3:8b"))
    assert preview.verdict == "refused" and preview.code == "worker_offline" and preview.fit_status == "fits"
    assert refused(env, "qwen3:8b").code == "worker_offline"


@pytest.mark.parametrize(
    ("fields", "code"),
    [
        ({"state": "revoked"}, "worker_revoked"),
        ({"state": "offline"}, "worker_offline"),
        ({"capabilities": frozenset({"auto_update"})}, "agent_too_old"),
        ({"security": {"runtimes": {"ollama": {"ok": False, "issues": ["x"]}}}}, "runtime_not_safe"),
        ({"security": {"runtimes": {}}}, "runtime_not_safe"),
    ],
)
def test_worker_level_refusals(env, fields, code):
    env.workers.add(**fields)
    error = refused(env, "qwen3:8b")
    assert error.code == code
    if code == "agent_too_old":
        assert error.details["agent_version"] == "2.0"
    assert env.transport.sent == []


def test_a_worker_without_ollama_is_refused(env):
    env.transport.runtimes = frozenset({"vllm"})
    assert refused(env, "qwen3:8b").code == "runtime_not_supported"


@pytest.mark.parametrize(
    ("runtimes", "model", "code"),
    [
        (frozenset({"ollama"}), "Qwen3-8B-Q4_K_M.gguf", "runtime_not_supported"),
        (frozenset({"llamacpp"}), "qwen3:8b", "runtime_not_supported"),
        (frozenset({"openai_compatible"}), "qwen3:8b", "runtime_not_supported"),
        (frozenset({"ollama", "llamacpp"}), "Qwen3-8B-Q4_K_M.gguf", "runtime_not_safe"),  # only ollama reported safe
    ],
)
def test_the_reference_kind_picks_the_runtime_that_installs_it(env, runtimes, model, code):
    env.transport.runtimes = runtimes
    assert refused(env, model).code == code
    assert env.transport.sent == []


def test_an_unknown_worker_is_not_found(env):
    with pytest.raises(PushError) as caught:
        run(env.service.preflight("nobody", "qwen3:8b"))
    assert caught.value.code == "worker_not_found"
    assert refused(env, "qwen3:8b", worker_id="nobody").code == "worker_not_found"
    assert run(env.ops.list_for("nobody")) == []


def test_a_profile_figure_replaces_the_registry_estimate(env):
    from server.governance.catalog import ModelProfile

    run(env.catalog_store.insert_profile_if_absent(ModelProfile("qwen3:8b", "admin", vram_gb={"ollama": 30.0})))
    result = run(env.service.preflight("w1", "qwen3:8b"))
    assert result.vram_source == "profile" and result.vram_gb == 30.0 and result.pending_warnings == ("too_large",)


# --- already installed, one push at a time -----------------------------------------------------


@pytest.mark.parametrize(
    ("installed", "asked"),
    [("qwen3:8b", "qwen3:8b"), ("llama3.2:latest", "llama3.2"), ("llama3.2:3b", "library/llama3.2:3b")],
)
def test_an_installed_model_creates_no_download(env, installed, asked):
    env.transport.installed = frozenset({installed})
    outcome = run(env.service.push("w1", asked, [], actor=ADMIN))
    assert outcome.status == "already_installed" and outcome.operation is None
    assert env.transport.sent == [] and run(env.ops.list_for("w1")) == []


def test_a_second_push_is_refused_while_one_is_active_and_names_the_running_model(env):
    first = run(env.service.push("w1", "qwen3:8b", [], actor=ADMIN)).operation
    error = refused(env, "llama3.2:3b")
    assert error.code == "push_in_progress" and error.details["model"] == "qwen3:8b"
    assert error.details["operation_id"] == first.id
    assert [t for t in env.transport.sent if t[0] == "push"] == [("push", "w1", "qwen3:8b", None)]
    assert "worker.model_push_refused" in env.actions()


def test_the_mirror_of_the_gateway_is_sent_and_a_request_cannot_choose_a_host():
    env = Env(registry=reader(mirror="mirror.internal:5000"))
    run(env.service.push("w1", "qwen3:8b", [], actor=ADMIN))
    assert env.transport.sent[-1] == ("push", "w1", "qwen3:8b", "mirror.internal:5000")
    # A host-looking prefix is only a namespace: the registry host is always the Gateway's own setting.
    hosts: list = []

    def handler(request):
        hosts.append(request.url.host)
        return registry_handler(request)

    other = Env(registry=RegistryReader(httpx.AsyncClient(transport=httpx.MockTransport(handler)), MetadataCache()))
    run(other.service.preflight("w1", "evil.example/qwen3:8b"))
    assert set(hosts) == {"registry.ollama.ai"}
    assert refused(Env(), "https://evil.example/qwen3:8b").code == "invalid_model_reference"


def test_a_failed_send_leaves_the_push_waiting_for_the_worker(env):
    env.transport.accept = False
    outcome = run(env.service.push("w1", "qwen3:8b", [], actor=ADMIN))
    assert outcome.status == "started" and outcome.operation.state == "interrupted"
    assert outcome.operation.interrupted_at == env.clock.now


# --- progress, result, cancel ------------------------------------------------------------------


def test_progress_and_completion_update_the_operation_and_leave_the_allocation_alone(env):
    run(env.allocation_store.replace("w1", [Allocation("w1", "other:1b", ADMIN, ACTIVE)]))
    op = run(env.service.push("w1", "qwen3:8b", [], actor=ADMIN)).operation
    run(env.service.on_progress("w1", proto.ModelPushProgress("qwen3:8b", 100, 1000)))
    got = run(env.ops.get(op.id))
    assert (got.state, got.bytes_done, got.bytes_total) == ("downloading", 100, 1000)
    run(env.service.on_push_result("w1", proto.ModelPushResult("qwen3:8b", "completed", size_bytes=5_000_000_000)))
    done = run(env.ops.get(op.id))
    assert done.state == "completed" and done.finished_at == env.clock.now
    assert [a.model for a in run(env.allocation_store.list_for("w1"))] == ["other:1b"]
    assert "worker.model_push_completed" in env.actions()
    # A model the Catalog did not know is registered as pending_approval, with a provisional profile.
    assert run(env.catalog.state_of("qwen3:8b")) is ModelState.PENDING_APPROVAL
    assert run(env.catalog.get_profile("qwen3:8b")).provisional is True
    # A progress or result after the end changes nothing.
    run(env.service.on_progress("w1", proto.ModelPushProgress("qwen3:8b", 5, 1000)))
    assert run(env.ops.get(op.id)).bytes_done == 100


def test_a_failed_result_keeps_the_code_and_a_new_push_may_start(env):
    op = run(env.service.push("w1", "qwen3:8b", [], actor=ADMIN)).operation
    run(env.service.on_push_result("w1", proto.ModelPushResult("qwen3:8b", "failed", code="stalled")))
    failed = run(env.ops.get(op.id))
    assert (failed.state, failed.result_code) == ("failed", "stalled")
    event = [e for e in env.audit.events if e.action == "worker.model_push_failed"][0]
    assert event.result == "failure" and event.details["code"] == "stalled"
    assert run(env.service.push("w1", "qwen3:8b", [], actor=ADMIN)).status == "started"


def test_cancel_sends_the_cancel_message_and_ends_the_push(env):
    op = run(env.service.push("w1", "qwen3:8b", [], actor=ADMIN)).operation
    cancelled = run(env.service.cancel("w1", op.id, actor=ADMIN))
    assert cancelled.state == "cancelled" and cancelled.finished_at is not None
    assert ("cancel", "w1", "qwen3:8b") in env.transport.sent
    assert "worker.model_push_cancelled" in env.actions()
    # Twice is not an error, and a late result from the worker changes nothing.
    assert run(env.service.cancel("w1", op.id, actor=ADMIN)).state == "cancelled"
    run(env.service.on_push_result("w1", proto.ModelPushResult("qwen3:8b", "completed")))
    assert run(env.ops.get(op.id)).state == "cancelled"


def test_cancel_of_an_unknown_or_foreign_operation_is_not_found(env):
    env.workers.add("w2")
    op = run(env.service.push("w1", "qwen3:8b", [], actor=ADMIN)).operation
    for worker_id, operation_id in (("w1", 999), ("w2", op.id)):
        with pytest.raises(PushError) as caught:
            run(env.service.cancel(worker_id, operation_id, actor=ADMIN))
        assert caught.value.code == "operation_not_found"


def test_the_latest_fifty_finished_operations_are_kept(env):
    for _ in range(55):
        run(env.service.push("w1", "qwen3:8b", [], actor=ADMIN))
        run(env.service.on_push_result("w1", proto.ModelPushResult("qwen3:8b", "failed", code="x")))
    assert len(run(env.ops.list_for("w1", limit=500))) == 50


# --- removal -----------------------------------------------------------------------------------


def remove(env: Env, model: str, worker_id: str = "w1"):
    return run(env.service.remove(worker_id, model, actor=ADMIN))


def test_a_removal_is_sent_and_completes(env):
    env.transport.installed = frozenset({"qwen3:8b"})
    outcome = remove(env, "qwen3:8b")
    assert outcome.status == "started" and outcome.operation.kind == "removal" and outcome.operation.state == "requested"
    assert env.transport.sent == [("remove", "w1", "qwen3:8b")]
    run(env.service.on_remove_result("w1", proto.ModelRemoveResult("qwen3:8b", "completed")))
    assert run(env.ops.get(outcome.operation.id)).state == "completed"
    assert env.actions() == ["worker.model_remove_requested", "worker.model_remove_completed"]


def test_a_removal_the_worker_refuses_as_busy_ends_failed_with_the_code(env):
    env.transport.installed = frozenset({"qwen3:8b"})
    op = remove(env, "qwen3:8b").operation
    run(env.service.on_remove_result("w1", proto.ModelRemoveResult("qwen3:8b", "failed", code="model_busy")))
    got = run(env.ops.get(op.id))
    assert (got.state, got.result_code) == ("failed", "model_busy")


def test_removal_refusals(env):
    env.transport.installed = frozenset({"qwen3:8b", "llama3.2:latest"})
    run(env.allocation_store.replace("w1", [Allocation("w1", "llama3.2", ADMIN, ACTIVE)]))
    with pytest.raises(PushError) as caught:
        remove(env, "llama3.2")
    assert caught.value.code == "model_allocated"
    with pytest.raises(PushError) as caught:
        remove(env, "Bad Name")
    assert caught.value.code == "invalid_model_reference"
    env.transport.installed = frozenset()
    run(env.service.push("w1", "qwen3:8b", [], actor=ADMIN))  # a download of the same model is running
    env.transport.installed = frozenset({"qwen3:8b"})
    with pytest.raises(PushError) as caught:
        remove(env, "qwen3:8b")
    assert caught.value.code == "push_in_progress" and caught.value.details["model"] == "qwen3:8b"
    assert [e.action for e in env.audit.events if "remove" in e.action] == ["worker.model_remove_refused"] * 3
    assert not any(r.kind == "removal" for r in run(env.ops.list_for("w1")))


def test_a_model_that_is_not_installed_is_already_absent(env):
    env.transport.installed = frozenset({"other:1b"})
    outcome = remove(env, "qwen3:8b")
    assert outcome.status == "already_absent" and outcome.operation is None and env.transport.sent == []


def test_a_removal_needs_a_connected_worker_and_a_failed_send_ends_it(env):
    env.transport.installed = frozenset({"qwen3:8b"})
    env.transport.accept = False
    with pytest.raises(PushError) as caught:
        remove(env, "qwen3:8b")
    assert caught.value.code == "worker_offline"
    assert run(env.ops.list_for("w1"))[0].state == "failed"
    env.transport.connected.clear()
    with pytest.raises(PushError) as caught:
        remove(env, "qwen3:8b")
    assert caught.value.code == "worker_offline"


def test_canonical_reference_matches_what_ollama_lists():
    assert canonical_reference("llama3.2") == "llama3.2:latest"
    assert canonical_reference("library/llama3.2:3b") == "llama3.2:3b"
    assert canonical_reference("someone/model:7b") == "someone/model:7b"
    assert canonical_reference("not valid") == "not valid"
