"""Administrator routes behind the panel screens: reads, catalog and allocation writes, audit filters."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient

from server.admin.routes import build_router
from server.audit import AuditRecord, MemoryAuditLog
from server.errors import install_error_handlers
from server.governance.allocation import (
    PENDING_OWNER,
    Allocation,
    AllocationService,
    Gpu,
    MemoryAllocationStore,
    MemoryHardwareDirectory,
    WorkerHardware,
)
from server.governance.catalog import CatalogService, MemoryCatalogStore, ModelProfile, ModelState
from server.quotas.ledger import MemoryUsageStore, UsageLedger, UsageRecord
from server.quotas.limits import MemoryOverrideStore, QuotaService

NOW = datetime.now(timezone.utc)
OWNER_ID = "2e3f5a70-0000-4000-8000-0000000000aa"


def worker_row(worker_id="w1", name="gpu-box", owner=None):
    return {
        "id": worker_id,
        "name": name,
        "state": "online",
        "last_heartbeat_at": NOW.isoformat(),
        "hardware": {"gpus": [{"name": "RTX 4090", "vram_total_gb": 24, "vram_free_gb": 20}], "cpu_threads": 16},
        "security": {},
        "mode": "strict",
        "owner_user_id": OWNER_ID if owner else None,
        "owner_email": owner,
        "sharing": "shared",
        "os": "windows",
        "created_at": NOW.isoformat(),
        "models": [
            {
                "model": "llama3:8b",
                "runtime": "ollama",
                "loaded": True,
                "max_concurrency": 2,
                "fit_status": "fits",
                "fit_reason": "",
                "required_vram_gb": 6.5,
                "usable_vram_gb": 22.0,
                "gpu_residency": None,
                "fit_checked_at": NOW.isoformat(),
            }
        ],
        "active_jobs": 1,
        "capacity": 2,
        "local_usage": {"requests": 0, "input_tokens": 0, "output_tokens": 0},
    }


class FakeReader:
    def __init__(self):
        self.rows = [worker_row()]
        self.auto_rows = [
            {"tier": 1, "model": "small", "downgraded": False, "count": 3},
            {"tier": 3, "model": "small", "downgraded": True, "count": 2},
            {"tier": 3, "model": "big", "downgraded": False, "count": 5},
        ]

    async def workers(self, local_since):
        return [dict(r) for r in self.rows]

    async def jobs(self, state, limit):
        return [{"id": "j1", "state": state or "queued", "limit": limit}]

    async def benchmarks(self, model, worker_id):
        return [{"worker_id": worker_id or "w1", "model": model or "m", "concurrency": 1}]

    async def owner_labels(self, user_ids):
        return {OWNER_ID: "o@example"} if OWNER_ID in user_ids else {}

    async def quota_users(self, since):
        return [{"user_id": "11111111-1111-4111-8111-111111111111", "email": "ana@example"}]

    async def alias_groups(self):
        return {}

    async def identities_page(self, f, now=None):
        user = {
            "user_id": "11111111-1111-4111-8111-111111111111",
            "email": "ana@example",
            "name": "Ana",
            "first_seen_at": None,
            "last_seen_at": None,
            "used": {"5h": 30.0, "week": 30.0, "month": 30.0},
            "override": None,
        }
        return [user], 1

    async def local_usage(self, since):
        return [{"worker_id": "w1", "worker_name": "gpu-box", "email": "ana@example", "requests": 2}]

    async def auto_choices(self, since):
        return list(self.auto_rows)


class FakeAuditLog:
    def __init__(self):
        self.calls = []

    async def query(self, **kwargs):
        self.calls.append(kwargs)
        return [AuditRecord(1, NOW, "admin", "model.state_changed", "m", "192.0.2.1", "success", {"to": "available"})]


def test_a_worker_under_a_timed_pause_is_not_counted_in_the_fits_on_figures():
    client, catalog, usage, *_, reader = make_client()
    run(seed(catalog, usage))
    soon = datetime.now(timezone.utc) + timedelta(hours=1)
    reader.rows[0].update(
        pause_started_at=(soon - timedelta(hours=2)).isoformat(), pause_duration_seconds=7200,
        paused_until=soon.isoformat(), paused_by="owner",
    )  # fmt: skip
    by_name = {m["model"]: m for m in client.get("/pleiades/admin/models").json()["models"]}
    assert by_name["llama3:8b"]["fit_workers"]["ollama"] == []
    reader.rows[0]["paused_until"] = (datetime.now(timezone.utc) - timedelta(seconds=1)).isoformat()
    by_name = {m["model"]: m for m in client.get("/pleiades/admin/models").json()["models"]}
    assert [w["name"] for w in by_name["llama3:8b"]["fit_workers"]["ollama"]] == ["gpu-box"]


def make_client(admin=lambda: "admin@example", with_audit_log=True, extra_workers=()):
    events = MemoryAuditLog()
    catalog = CatalogService(MemoryCatalogStore(), events)
    hardware = MemoryHardwareDirectory([WorkerHardware("w1", (Gpu("RTX 4090", 24, 20),)), *extra_workers])
    allocations = AllocationService(catalog, hardware, MemoryAllocationStore(), events)
    usage = MemoryUsageStore()
    ledger = UsageLedger(usage)
    quota = QuotaService(ledger, MemoryOverrideStore(), {"5h": 1000, "week": None, "month": None})
    audit_log = FakeAuditLog() if with_audit_log else None
    reader = FakeReader()

    class Hub:
        def connected(self):
            return ["w1"]

    app = FastAPI()
    app.include_router(
        build_router(
            reader=reader,
            catalog=catalog,
            allocations=allocations,
            quota=quota,
            audit_log=audit_log,
            hub=Hub(),
            upstreams=lambda: [{"name": "ext", "provider": "openai", "host": "api.example.org", "max_concurrency": 4}],
            admin_dependency=admin,
        )
    )
    install_error_handlers(app)
    client = TestClient(app)
    client.allocations = allocations
    return client, catalog, usage, events, audit_log, reader


async def seed(catalog, usage):
    await catalog.announce("llama3:8b", "ollama", family="llama", vram_gb=6)
    await catalog.save_profile(
        ModelProfile("llama3:8b", "admin", family="llama", vram_gb={"ollama": 6}, tier=2, multiplier=2.0), actor="admin"
    )
    await catalog.save_profile(ModelProfile("huge", "admin", vram_gb={"ollama": 80}), actor="admin")
    await usage.insert(UsageRecord("11111111-1111-4111-8111-111111111111", "ana@example", "llama3:8b", "llama3:8b", 10, 20, 1.0, datetime.now(timezone.utc)))


@pytest.fixture()
def stack():
    return make_client()


def run(coro):
    import asyncio

    return asyncio.run(coro)


def test_cluster_lists_workers_connection_and_upstreams(stack):
    client, *_ = stack
    body = client.get("/pleiades/admin/cluster").json()
    assert body["workers"][0]["name"] == "gpu-box" and body["workers"][0]["connected"] is True
    assert body["upstreams"] == [
        {"name": "ext", "provider": "openai", "host": "api.example.org", "max_concurrency": 4}
    ]


def test_jobs_filter_and_rejects_an_unknown_state(stack):
    client, *_ = stack
    assert client.get("/pleiades/admin/jobs?state=queued&limit=5").json()["jobs"][0]["limit"] == 5
    assert client.get("/pleiades/admin/jobs?state=nope").status_code == 400


def test_routes_refuse_a_caller_that_is_not_an_administrator():
    def deny():
        raise HTTPException(403, detail={"code": "forbidden", "message": "no"})

    client = make_client(admin=deny)[0]
    for path in ("cluster", "jobs", "models", "benchmarks", "allocations", "quotas", "auto", "audit"):
        assert client.get(f"/pleiades/admin/{path}").status_code == 403


def test_models_show_state_profile_and_the_workers_that_fit():
    client, catalog, usage, *_ = make_client()
    run(seed(catalog, usage))
    body = client.get("/pleiades/admin/models").json()
    by_name = {m["model"]: m for m in body["models"]}
    assert by_name["llama3:8b"]["state"] == "pending_approval"
    assert by_name["llama3:8b"]["profile"]["multiplier"] == 2.0
    assert [w["name"] for w in by_name["llama3:8b"]["fit_workers"]["ollama"]] == ["gpu-box"]
    assert by_name["llama3:8b"]["announced_by"][0]["worker"] == "gpu-box"
    assert "available" in body["states"]


def test_state_change_needs_a_reason_for_unavailable_and_is_audited():
    client, catalog, usage, events, *_ = make_client()
    run(seed(catalog, usage))
    ok = client.put("/pleiades/admin/models/state", json={"model": "llama3:8b", "state": "available"})
    assert ok.status_code == 200 and ok.json()["state"] == "available"
    assert client.put("/pleiades/admin/models/state", json={"model": "llama3:8b", "state": "blocked"}).status_code == 400
    assert client.put("/pleiades/admin/models/state", json={"model": "llama3:8b", "state": "bogus"}).status_code == 400
    assert client.put("/pleiades/admin/models/state", json={"model": "ghost", "state": "available"}).status_code == 404
    blocked = client.put(
        "/pleiades/admin/models/state", json={"model": "llama3:8b", "state": "blocked", "reason": "license"}
    )
    assert blocked.json()["reason"] == "license"
    changes = [e for e in events.events if e.action == "model.state_changed"]
    assert [e.actor for e in changes] == ["admin@example"] * 2


def test_profile_save_validates_and_delete_removes_it():
    client, catalog, usage, events, *_ = make_client()
    run(seed(catalog, usage))
    assert client.put("/pleiades/admin/models/profile", json={"model": "x", "tier": 9}).status_code == 400
    saved = client.put("/pleiades/admin/models/profile", json={"model": "llama3:8b", "tier": 3, "multiplier": 3})
    assert saved.status_code == 200 and saved.json()["tier"] == 3 and saved.json()["provisional"] is False
    assert any(e.action == "model_profile.multiplier_changed" for e in events.events)
    assert client.delete("/pleiades/admin/models/profile", params={"model": "llama3:8b"}).status_code == 200
    assert client.delete("/pleiades/admin/models/profile", params={"model": "llama3:8b"}).status_code == 404


async def _approve(catalog, *models):
    for model in models:
        await catalog.announce(model, "ollama")
        await catalog.set_state(model, ModelState.AVAILABLE, actor="admin")


def test_allocation_is_stored_and_a_refused_one_reports_required_and_available_vram():
    client, catalog, usage, events, *_ = make_client()
    run(seed(catalog, usage))
    run(_approve(catalog, "llama3:8b", "huge"))
    ok = client.put("/pleiades/admin/workers/w1/allocation", json={"models": [{"model": "llama3:8b", "runtime": "ollama"}]})
    assert ok.status_code == 200 and ok.json()["allocations"][0]["state"] == "active"
    listing = client.get("/pleiades/admin/allocations").json()
    assert listing["workers"][0]["allocations"][0]["model"] == "llama3:8b"
    assert listing["workers"][0]["vram_free_gb"] == 20
    assert listing["workers"][0]["announced"][0] == {
        "model": "llama3:8b",
        "runtime": "ollama",
        "fit_status": "fits",
        "fit_reason": "",
        "required_vram_gb": 6.5,
        "usable_vram_gb": 22.0,
        "gpu_residency": None,
        "fit_checked_at": NOW.isoformat(),
    }
    refused = client.put("/pleiades/admin/workers/w1/allocation", json={"models": [{"model": "huge", "runtime": "ollama"}]})
    assert refused.status_code == 409
    details = refused.json()["details"]
    assert details["required_gb"] == 80 and details["available_gb"] == 24 and details["reason"] == "allocation_refused"
    assert client.put("/pleiades/admin/workers/ghost/allocation", json={"models": []}).status_code == 404
    bad = client.put("/pleiades/admin/workers/w1/allocation", json={"models": [{"model": "a", "runtime": "x"}]})
    assert bad.status_code == 400
    assert any(e.action == "worker_allocation.set" for e in events.events)


def test_allocation_runtime_is_optional_and_empty_means_the_worker_preference():
    client, catalog, usage, *_ = make_client()
    run(seed(catalog, usage))
    run(_approve(catalog, "llama3:8b"))
    ok = client.put("/pleiades/admin/workers/w1/allocation", json={"models": [{"model": "llama3:8b"}]})
    assert ok.status_code == 200
    assert ok.json()["allocations"] == [{"model": "llama3:8b", "state": "active", "requested_by": "admin@example", "runtime": ""}]
    # The Worker gets no runtime key, so it decides by its own preference.
    assert run(client.allocations.worker_body("w1"))["models"] == [{"model": "llama3:8b", "vllm_args": {}}]
    assert client.get("/pleiades/admin/allocations").json()["workers"][0]["reported_runtimes"] == ["ollama"]


def test_allocation_runtime_must_be_one_the_worker_reports_and_is_stored_and_sent():
    client, catalog, usage, _events, _audit, reader = make_client()
    run(seed(catalog, usage))
    run(_approve(catalog, "llama3:8b"))
    run(
        catalog.save_profile(
            ModelProfile("llama3:8b", "admin", family="llama", vram_gb={"ollama": 6, "llamacpp": 6}, tier=2, multiplier=2.0),
            actor="admin",
        )
    )
    body = {"models": [{"model": "llama3:8b", "runtime": "llamacpp"}]}
    refused = client.put("/pleiades/admin/workers/w1/allocation", json=body)
    assert refused.status_code == 400  # the worker reported only ollama
    reader.rows[0]["models"].append({"model": "other", "runtime": "llamacpp", "loaded": False, "max_concurrency": 1})
    ok = client.put("/pleiades/admin/workers/w1/allocation", json=body)
    assert ok.status_code == 200 and ok.json()["allocations"][0]["runtime"] == "llamacpp"
    assert run(client.allocations.worker_body("w1"))["models"][0]["runtime"] == "llamacpp"
    listing = client.get("/pleiades/admin/allocations").json()["workers"][0]
    assert listing["allocations"][0]["runtime"] == "llamacpp"


def test_quotas_list_use_by_window_with_local_use_apart():
    client, catalog, usage, *_ = make_client()
    run(seed(catalog, usage))
    body = client.get("/pleiades/admin/quotas").json()
    user = body["users"][0]
    assert user["email"] == "ana@example"
    assert user["windows"]["5h"]["used"] == 30 and user["limits"]["5h"] == 1000
    assert body["defaults"]["5h"] == 1000
    assert body["local_usage"][0]["worker_name"] == "gpu-box"


def test_auto_distribution_by_tier_and_model():
    client, *_ = make_client()
    body = client.get("/pleiades/admin/auto?days=30").json()
    assert body["total"] == 10 and body["downgraded"] == 2
    assert [t["count"] for t in body["by_tier"]] == [3, 0, 7, 0]
    assert body["by_model"][0] == {"model": "small", "count": 5} or body["by_model"][0]["count"] == 5
    assert client.get("/pleiades/admin/auto?days=0").status_code == 400


def test_audit_passes_the_filters_and_answers_when_there_is_no_database():
    client, _, _, _, audit_log, _ = make_client()
    body = client.get(
        "/pleiades/admin/audit",
        params={"actor": "admin", "action": "model.state_changed", "since": "2026-01-01T00:00:00Z", "limit": 10},
    ).json()
    assert body["available"] is True and body["records"][0]["action"] == "model.state_changed"
    call = audit_log.calls[0]
    assert call["actor"] == "admin" and call["action"] == "model.state_changed" and call["limit"] == 10
    assert call["since"] == datetime(2026, 1, 1, tzinfo=timezone.utc) and call["until"] is None
    empty = make_client(with_audit_log=False)[0].get("/pleiades/admin/audit").json()
    assert empty == {"available": False, "records": []}


# -- worker model management --


def test_admin_allocation_of_a_model_the_catalog_does_not_allow_returns_409_with_refusals():
    client, catalog, usage, events, *_ = make_client()
    run(seed(catalog, usage))  # llama3:8b stays pending_approval
    run(catalog.save_profile(ModelProfile("blk", "admin", vram_gb={"ollama": 4}), actor="admin"))
    run(catalog.announce("blk", "ollama"))
    run(catalog.set_state("blk", ModelState.BLOCKED, actor="admin", reason="license"))
    resp = client.put(
        "/pleiades/admin/workers/w1/allocation",
        json={"models": [{"model": "llama3:8b", "runtime": "ollama"}, {"model": "blk", "runtime": "ollama"}]},
    )
    assert resp.status_code == 409
    details = resp.json()["details"]
    assert details["reason"] == "model_not_allowed"
    assert {r["model"] for r in details["refusals"]} == {"llama3:8b", "blk"}
    assert all({"code", "model", "state", "reason"} <= set(r) for r in details["refusals"])
    assert not [e for e in events.events if e.action == "worker_allocation.set"]


def test_admin_allocation_on_a_personal_worker_is_active_at_once_and_audits_actor_kind():
    personal = WorkerHardware("p1", (Gpu("RTX 4090", 24, 24),), OWNER_ID)
    client, catalog, usage, events, *_ = make_client(extra_workers=(personal,))
    allocations = client.allocations
    run(seed(catalog, usage))
    run(catalog.set_state("llama3:8b", ModelState.AVAILABLE, actor="admin"))
    # A row left waiting for the Owner by an earlier build is discarded by the Admin_Allocation.
    run(allocations._store.replace("p1", [Allocation("p1", "old", "admin", PENDING_OWNER)]))
    resp = client.put(
        "/pleiades/admin/workers/p1/allocation", json={"models": [{"model": "llama3:8b", "runtime": "ollama"}]}
    )
    assert resp.status_code == 200, resp.text
    assert [a["state"] for a in resp.json()["allocations"]] == ["active"]
    assert run(allocations.pending("p1")) == []
    audited = [e for e in events.events if e.action == "worker_allocation.set"]
    details = audited[-1].details
    assert details["actor_kind"] == "admin" and details["state"] == "active"
    assert details["owner_user_id"] == OWNER_ID and details["discarded_pending"] == ["old"]
    # The Owner's accept now finds nothing waiting and changes nothing.
    assert run(allocations.accept("p1", actor="owner")) == []
    assert [a.model for a in run(allocations.list_for("p1"))] == ["llama3:8b"]


def test_admin_allocation_of_a_pending_approval_model_is_refused_on_a_personal_worker_too():
    personal = WorkerHardware("p1", (Gpu("RTX 4090", 24, 24),), OWNER_ID)
    client, catalog, usage, *_ = make_client(extra_workers=(personal,))
    run(seed(catalog, usage))  # llama3:8b stays pending_approval
    resp = client.put(
        "/pleiades/admin/workers/p1/allocation", json={"models": [{"model": "llama3:8b", "runtime": "ollama"}]}
    )
    assert resp.status_code == 409
    assert resp.json()["details"]["reason"] == "model_not_allowed"

def test_allocations_listing_carries_fit_fields_for_each_announced_model():
    client, _, _, _, _, reader = make_client()
    reader.rows[0]["models"].append({"model": "old", "runtime": "ollama", "loaded": False, "max_concurrency": 1})
    announced = {m["model"]: m for m in client.get("/pleiades/admin/allocations").json()["workers"][0]["announced"]}
    assert announced["llama3:8b"]["fit_status"] == "fits" and announced["llama3:8b"]["required_vram_gb"] == 6.5
    assert announced["llama3:8b"]["usable_vram_gb"] == 22.0
    assert announced["old"]["fit_status"] is None and announced["old"]["fit_checked_at"] is None


def test_model_requests_list_only_pending_ones_and_are_admin_only():
    client, catalog, *_ = make_client()
    run(catalog.announce("req-a", "ollama", size_bytes=4_000_000_000, worker_id="w1", owner_user_id=OWNER_ID))
    run(catalog.announce("req-b", "ollama", vram_gb=5, worker_id="w1", owner_user_id=OWNER_ID))
    listed = client.get("/pleiades/admin/model-requests").json()["requests"]
    assert {r["model"] for r in listed} == {"req-a", "req-b"}
    first = next(r for r in listed if r["model"] == "req-a")
    assert first["owner_user_id"] == OWNER_ID and first["owner_email"] == "o@example" and first["worker"] == "gpu-box" and first["provisional_vram_gb"] > 0
    run(catalog.set_state("req-b", ModelState.BLOCKED, actor="admin", reason="no"))
    assert [r["model"] for r in client.get("/pleiades/admin/model-requests").json()["requests"]] == ["req-a"]

    def deny():
        raise HTTPException(403, detail={"code": "forbidden", "message": "no"})

    assert make_client(admin=deny)[0].get("/pleiades/admin/model-requests").status_code == 403


def test_approving_a_model_without_vram_returns_vram_required_and_keeps_it_pending():
    client, catalog, *_ = make_client()
    run(catalog.announce("novram", "ollama"))
    resp = client.put("/pleiades/admin/models/state", json={"model": "novram", "state": "available"})
    assert resp.status_code == 400 and resp.json()["error"] == "vram_required"
    assert run_get_state(catalog, "novram") is ModelState.PENDING_APPROVAL
    client.put("/pleiades/admin/models/profile", json={"model": "novram", "vram_gb": {"ollama": 8}})
    ok = client.put("/pleiades/admin/models/state", json={"model": "novram", "state": "available"})
    assert ok.status_code == 200


def run_get_state(catalog, model):
    return run(catalog.get(model)).state
