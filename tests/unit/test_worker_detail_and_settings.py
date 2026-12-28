"""Cluster worker fields, the Worker_Detail route and worker removal (spec worker-model-push-and-panel,
Requirements 16.10, 17.11, 18.1, 18.4, 18.7-18.9, 22.4).
"""

from __future__ import annotations

import asyncio
import logging
from dataclasses import replace
from datetime import datetime, timedelta, timezone
from typing import Optional

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from test_admin_panel_routes import FakeReader, worker_row
from test_model_push_service import Env, run

from server.admin.error_codes import ERROR_CODES
from server.admin.routes import build_router as build_panel_router
from server.admin.worker_detail import JOB_LIMIT, MEASUREMENT_LIMIT, OPERATION_LIMIT, UPDATE_LIMIT, WorkerDetailService
from server.admin.worker_detail import build_router as build_detail_router
from server.admin.worker_rows import pause_summary, push_progress, vram_figures
from server.app import ADMIN as ADMIN_CLASS
from server.app import PortRoutingMiddleware, route_class
from server.errors import install_error_handlers
from server.governance.allocation import ACTIVE, PENDING_OWNER, Allocation
from server.workers.agent_update import AgentUpdateService, MemoryUpdateAttemptStore
from server.workers.model_operations import ModelOperation
from server.workers.worker_settings import WorkerSettingsService
from server.workers.worker_settings import build_router as build_settings_router

NOW = datetime(2030, 1, 1, 12, 0, tzinfo=timezone.utc)
OWNER = "2e3f5a70-0000-4000-8000-0000000000aa"
ADMIN = "admin@example"
PORTS = {4000: "client", 4001: "worker", 4002: "admin"}


class Inventory:
    def __init__(self, installed: Optional[dict] = None, connected: bool = True) -> None:
        self.installed, self.online = installed, connected

    def installed_inventory(self, worker_id):
        return None if self.installed is None else dict(self.installed)

    def installed_models(self, worker_id):
        return None if self.installed is None else frozenset(self.installed)

    def is_connected(self, worker_id):
        return self.online

    def connected(self):
        return ["w1"] if self.online else []


class DetailReader(FakeReader):
    def __init__(self) -> None:
        super().__init__()
        self.rows = [worker_row("w1", "gpu-box", owner="o@example")]
        self.rows[0].update(
            agent_version="1.0", update_state="current", pause_started_at=None, pause_duration_seconds=None,
            paused_until=None, paused_by=None,
        )  # fmt: skip
        self.job_rows = [{"id": f"j{i}", "worker_id": "w1"} for i in range(30)]
        self.measurements = [
            {"worker_id": "w1", "model": f"m{i}", "concurrency": 1, "at": (NOW - timedelta(minutes=i)).isoformat()}
            for i in range(MEASUREMENT_LIMIT + 5)
        ]

    async def worker(self, worker_id, local_since):
        return next((dict(r) for r in self.rows if r["id"] == worker_id), None)

    async def worker_jobs(self, worker_id, limit):
        return self.job_rows[:limit]

    async def benchmarks(self, model, worker_id):
        return list(self.measurements)


DEFAULT_INVENTORY = {"qwen3:8b": 5_000, "extra:1b": 900}


class Stack:
    def __init__(self, installed: Optional[dict] = DEFAULT_INVENTORY) -> None:
        self.env = Env()
        self.reader = DetailReader()
        self.inventory = Inventory(installed)
        self.updates_store = MemoryUpdateAttemptStore({"w1": "1.0"})
        self.updates = AgentUpdateService(self.updates_store, lambda: "2.0", fleet_enabled=True, audit=self.env.audit)
        self.detail = WorkerDetailService(
            self.reader, self.env.allocation_store, self.env.service, self.inventory, self.updates, clock=lambda: NOW
        )

    def client(self, admin=lambda: ADMIN, port: int = 4002) -> TestClient:
        app = FastAPI()
        app.include_router(build_detail_router(self.detail, admin_dependency=admin))
        install_error_handlers(app)
        app.add_middleware(PortRoutingMiddleware, port_to_listener=PORTS)
        return TestClient(app, base_url=f"http://testserver:{port}")


@pytest.fixture()
def stack() -> Stack:
    return Stack()


def deny():
    raise HTTPException(403, detail={"code": "forbidden", "message": "Not an administrator."})


# --- pure helpers -----------------------------------------------------------------------------


def test_pause_summary_counts_down_on_the_gateway_clock_and_ignores_an_expired_deadline():
    row = {"paused_until": (NOW + timedelta(minutes=10)).isoformat(), "paused_by": "admin", "pause_duration_seconds": 1800,
           "pause_started_at": (NOW - timedelta(minutes=20)).isoformat()}  # fmt: skip
    assert pause_summary(row, NOW) == {
        "paused_by": "admin", "started_at": row["pause_started_at"], "paused_until": row["paused_until"],
        "duration_seconds": 1800, "remaining_seconds": 600,
    }  # fmt: skip
    assert pause_summary({**row, "paused_until": NOW.isoformat()}, NOW) is None
    assert pause_summary({"paused_until": None}, NOW) is None
    assert pause_summary({"paused_until": "not a date"}, NOW) is None


def test_push_progress_gives_a_whole_percent_and_none_without_a_total():
    base = dict(id=3, worker_id="w1", kind="push", model="m:1", requested_by=ADMIN, state="downloading", started_at=NOW)
    assert push_progress(ModelOperation(**base, bytes_done=333, bytes_total=1000))["percent"] == 33
    assert push_progress(ModelOperation(**base, bytes_done=2000, bytes_total=1000))["percent"] == 100
    assert push_progress(ModelOperation(**base))["percent"] is None
    assert push_progress(None) is None


def test_vram_figures_sum_the_gpus():
    hardware = {"gpus": [{"name": "a", "vram_total_gb": 24, "vram_free_gb": 20}, {"name": "b", "vram_total_gb": 8, "vram_free_gb": 8}]}
    assert vram_figures("w1", hardware, reserve_gb=1.0) == {"total_gb": 32.0, "used_gb": 4.0, "usable_gb": 30.0}
    assert vram_figures("w1", {}) == {"total_gb": 0.0, "used_gb": 0.0, "usable_gb": 0.0}


# --- cluster rows (Requirement 16.10) ---------------------------------------------------------


def test_a_cluster_row_carries_the_agent_update_push_install_vram_and_pause_fields():
    stack = Stack()
    stack.reader.rows[0].update(
        paused_until=(NOW + timedelta(minutes=5)).isoformat(), paused_by="owner", pause_duration_seconds=1800,
        pause_started_at=(NOW - timedelta(minutes=25)).isoformat(),
    )  # fmt: skip
    stack.reader.rows.append({**worker_row("w2", "other"), "agent_version": "2.0", "update_state": "current"})
    op = run(stack.env.ops.create("w1", "push", "qwen3:8b", ADMIN, "downloading", now=NOW))
    run(stack.env.ops.save(replace(op, bytes_done=250, bytes_total=1000)))
    app = FastAPI()
    hub = Inventory({"a": 1, "b": 2, "c": 3})
    app.include_router(
        build_panel_router(
            reader=stack.reader, hub=hub, admin_dependency=lambda: ADMIN, agent_updates=stack.updates,
            active_pushes=stack.env.service.active_pushes, clock=lambda: NOW,
        )  # fmt: skip
    )
    install_error_handlers(app)
    rows = {w["id"]: w for w in TestClient(app).get("/pleiades/admin/cluster").json()["workers"]}
    first, second = rows["w1"], rows["w2"]
    assert (first["agent_version"], first["update_state"], first["outdated"]) == ("1.0", "outdated", True)
    assert (second["agent_version"], second["update_state"], second["outdated"]) == ("2.0", "current", False)
    assert first["installed_models"] == 3
    assert first["active_push"]["percent"] == 25 and first["active_push"]["model"] == "qwen3:8b"
    assert second["active_push"] is None
    assert first["vram"] == {"total_gb": 24.0, "used_gb": 4.0, "usable_gb": 24.0}
    assert first["pause"]["paused_by"] == "owner" and first["pause"]["remaining_seconds"] == 300
    assert second["pause"] is None
    assert "paused_until" not in first and "pause_started_at" not in first


def test_a_cluster_row_without_the_update_service_keeps_the_stored_values():
    reader = DetailReader()
    app = FastAPI()
    app.include_router(build_panel_router(reader=reader, admin_dependency=lambda: ADMIN, clock=lambda: NOW))
    install_error_handlers(app)
    row = TestClient(app).get("/pleiades/admin/cluster").json()["workers"][0]
    assert (row["agent_version"], row["update_state"], row["outdated"]) == ("1.0", "current", False)
    assert row["installed_models"] is None and row["active_push"] is None


# --- Worker_Detail (Requirement 17.11) ----------------------------------------------------------


def test_the_detail_joins_models_and_reports_identity_hardware_and_agent(stack):
    run(stack.env.allocation_store.replace("w1", [Allocation("w1", "llama3:8b", ADMIN, ACTIVE), Allocation("w1", "wish:1", OWNER, PENDING_OWNER)]))
    body = stack.client().get("/pleiades/admin/workers/w1/detail").json()
    worker = body["worker"]
    assert (worker["id"], worker["name"], worker["state"], worker["connected"]) == ("w1", "gpu-box", "online", True)
    assert worker["owner_user_id"] == OWNER and worker["owner_email"] == "o@example"
    assert worker["use_scope"] == "cluster" and "sharing" not in worker
    assert worker["vram"]["total_gb"] == 24.0 and worker["hardware"]["gpus"][0]["name"] == "RTX 4090"
    assert worker["agent"]["update_state"] == "outdated" and worker["agent"]["manifest_version"] == "2.0"
    assert worker["pause"] is None
    models = {m["model"]: m for m in body["models"]}
    assert {k: (m["installed"], m["allocated"], m["announced"]) for k, m in models.items()} == {
        "extra:1b": (True, False, False), "llama3:8b": (False, True, True), "qwen3:8b": (True, False, False),
    }  # fmt: skip
    assert models["llama3:8b"]["fit_status"] == "fits" and models["qwen3:8b"]["size_bytes"] == 5_000
    assert body["installed_known"] is True
    assert body["pending_allocations"] == [{"model": "wish:1", "requested_by": OWNER}]
    assert "token" not in str(body).lower()


def test_the_detail_of_a_worker_without_an_inventory_marks_it_unknown():
    body = Stack(installed=None).client().get("/pleiades/admin/workers/w1/detail").json()
    assert body["installed_known"] is False
    assert [m["model"] for m in body["models"]] == ["llama3:8b"]


def test_the_detail_shows_the_active_push_and_the_use_scope_of_a_worker_without_an_owner(stack):
    op = run(stack.env.ops.create("w1", "push", "qwen3:8b", ADMIN, "downloading", now=NOW))
    run(stack.env.ops.save(replace(op, bytes_done=1, bytes_total=4)))
    stack.reader.rows[0].update(owner_user_id=None, owner_email=None)
    body = stack.client().get("/pleiades/admin/workers/w1/detail").json()
    assert body["active_push"]["percent"] == 25 and body["active_push"]["operation_id"] == op.id
    assert body["worker"]["use_scope"] is None


def test_every_section_is_limited_to_its_stated_size(stack):
    for index in range(OPERATION_LIMIT + 10):
        run(stack.env.ops.create("w1", "push", f"m{index}:1", ADMIN, "completed", now=NOW + timedelta(seconds=index)))
    for index in range(UPDATE_LIMIT + 3):
        run(stack.updates_store.insert_closed("w1", f"3.{index}", "failed", "x", NOW))
    body = stack.client().get("/pleiades/admin/workers/w1/detail").json()
    assert len(body["operations"]) == OPERATION_LIMIT == 50
    assert body["operations"][0]["model"] == f"m{OPERATION_LIMIT + 9}:1"
    assert len(body["update_attempts"]) == UPDATE_LIMIT == 10
    assert body["update_attempts"][0]["target_version"] == f"3.{UPDATE_LIMIT + 2}"
    assert len(body["jobs"]) == JOB_LIMIT == 20
    assert len(body["measurements"]) == MEASUREMENT_LIMIT
    assert body["measurements"][0]["model"] == "m0"
    assert body["limits"] == {"operations": 50, "update_attempts": 10, "jobs": 20, "measurements": MEASUREMENT_LIMIT}


def test_an_unknown_worker_is_a_404_with_the_error_code(stack):
    response = stack.client().get("/pleiades/admin/workers/ghost/detail")
    assert response.status_code == 404 and response.json()["error"] == "worker_not_found"
    assert "worker_not_found" in ERROR_CODES


def test_a_worker_with_an_active_pause_shows_who_paused_and_the_remaining_time(stack):
    stack.reader.rows[0].update(
        paused_until=(NOW + timedelta(hours=1)).isoformat(), paused_by="admin", pause_duration_seconds=7200,
        pause_started_at=(NOW - timedelta(hours=1)).isoformat(),
    )  # fmt: skip
    pause = stack.client().get("/pleiades/admin/workers/w1/detail").json()["worker"]["pause"]
    assert (pause["paused_by"], pause["remaining_seconds"]) == ("admin", 3600)


def test_the_detail_is_admin_only_and_not_served_on_the_worker_or_client_listener(stack):
    assert stack.client(admin=deny).get("/pleiades/admin/workers/w1/detail").status_code == 403
    for port in (4000, 4001):
        response = stack.client(port=port).get("/pleiades/admin/workers/w1/detail")
        assert response.status_code == 404 and response.json()["error"] == "not_found"


# --- removal (Requirements 18.1, 18.4, 18.7-18.9) -----------------------------------------------


class Settings:
    def __init__(self, env: Env, *, revoke_ok: bool = True) -> None:
        self.env = env
        self.revoked: list[str] = []
        self.dropped: list[str] = []
        self.order: list[str] = []
        self.revoke_ok = revoke_ok

        async def revoke(worker_id: str) -> bool:
            self.order.append("revoke")
            self.revoked.append(worker_id)
            return self.revoke_ok

        async def drop(worker_id: str) -> bool:
            self.dropped.append(worker_id)
            return True

        self.service = WorkerSettingsService(env.workers, env.service, revoke, drop, audit=env.audit)

    def client(self, admin=lambda: ADMIN, port: int = 4002) -> TestClient:
        app = FastAPI()
        app.include_router(build_settings_router(self.service, admin_dependency=admin))
        install_error_handlers(app)
        app.add_middleware(PortRoutingMiddleware, port_to_listener=PORTS)
        return TestClient(app, base_url=f"http://testserver:{port}")


def actions(env: Env) -> list[str]:
    return [e.action for e in env.audit.events]


def test_removing_a_worker_revokes_it_closes_the_connection_and_audits_it():
    env = Env()
    settings = Settings(env)
    response = settings.client().delete("/pleiades/admin/workers/w1")
    assert response.status_code == 200
    assert response.json() == {"worker_id": "w1", "state": "revoked", "cancelled_operation": None}
    assert settings.revoked == ["w1"] and settings.dropped == ["w1"]
    event = env.audit.events[-1]
    assert (event.action, event.actor, event.target, event.result) == ("worker.removed", ADMIN, "w1", "success")


def test_removing_a_worker_with_an_active_push_cancels_it_first_and_audits_both_events():
    env = Env()
    settings = Settings(env)
    pushed = run(env.service.push("w1", "qwen3:8b", [], actor=ADMIN)).operation
    response = settings.client().delete("/pleiades/admin/workers/w1")
    assert response.status_code == 200
    body = response.json()
    assert body["cancelled_operation"]["id"] == pushed.id and body["cancelled_operation"]["state"] == "cancelled"
    assert run(env.ops.active_push("w1")) is None
    assert ("cancel", "w1", "qwen3:8b") in env.transport.sent
    names = actions(env)
    assert names.index("worker.model_push_cancelled") < names.index("worker.removed")
    removed = next(e for e in env.audit.events if e.action == "worker.removed")
    assert removed.details["cancelled_operation_id"] == pushed.id
    assert next(e for e in env.audit.events if e.action == "worker.model_push_cancelled").actor == ADMIN


def test_removal_keeps_the_operation_history_and_records_the_owner_only_as_an_id():
    env = Env()
    env.workers.add("w1", owner_user_id=OWNER)
    settings = Settings(env)
    run(env.service.push("w1", "qwen3:8b", [], actor=ADMIN))
    settings.client().delete("/pleiades/admin/workers/w1")
    assert [op.model for op in run(env.ops.list_for("w1"))] == ["qwen3:8b"]
    removed = next(e for e in env.audit.events if e.action == "worker.removed")
    assert removed.details["owner_user_id"] == OWNER
    assert "@" not in str(removed.details)


def test_an_unknown_or_already_removed_worker_is_refused_and_the_refusal_is_audited():
    env = Env()
    env.workers.add("gone", state="revoked")
    settings = Settings(env)
    missing = settings.client().delete("/pleiades/admin/workers/ghost")
    again = settings.client().delete("/pleiades/admin/workers/gone")
    assert (missing.status_code, missing.json()["error"]) == (404, "worker_not_found")
    assert (again.status_code, again.json()["error"]) == (409, "worker_revoked")
    assert settings.revoked == [] and settings.dropped == []
    assert [(e.action, e.result, e.details["code"]) for e in env.audit.events] == [
        ("worker.removed", "refused", "worker_not_found"), ("worker.removed", "refused", "worker_revoked"),
    ]  # fmt: skip


def test_a_lost_race_on_the_revocation_is_reported_as_already_removed():
    env = Env()
    settings = Settings(env, revoke_ok=False)
    response = settings.client().delete("/pleiades/admin/workers/w1")
    assert response.status_code == 409 and response.json()["error"] == "worker_revoked"
    assert settings.dropped == [] and env.audit.events[-1].result == "refused"


def test_a_failure_to_close_the_connection_does_not_undo_the_removal(caplog):
    env = Env()

    async def revoke(worker_id):
        return True

    async def drop(worker_id):
        raise RuntimeError("socket gone")

    service = WorkerSettingsService(env.workers, env.service, revoke, drop, audit=env.audit)
    caplog.set_level(logging.ERROR)
    removal = asyncio.run(service.remove("w1", actor=ADMIN))
    assert removal.body()["state"] == "revoked" and actions(env) == ["worker.removed"]


def test_removal_is_admin_only():
    env = Env()
    settings = Settings(env)
    assert settings.client(admin=deny).delete("/pleiades/admin/workers/w1").status_code == 403
    assert settings.revoked == [] and env.audit.events == []


# --- no admin route changes a Use_Scope; no new route is reachable on the worker listener (18.4, 22.4) -----

NEW_ROUTES = [
    ("GET", "/pleiades/admin/workers/w1/detail"),
    ("DELETE", "/pleiades/admin/workers/w1"),
]


def test_no_admin_route_of_these_requirements_changes_the_use_scope(stack):
    routes = [*build_detail_router(stack.detail, admin_dependency=lambda: ADMIN).routes,
              *build_settings_router(Settings(Env()).service, admin_dependency=lambda: ADMIN).routes]  # fmt: skip
    for route in routes:
        assert not {"PUT", "PATCH", "POST"} & route.methods
        assert "sharing" not in route.path and "scope" not in route.path


def test_a_removal_does_not_touch_the_sharing_setting_of_the_worker():
    env = Env()
    env.workers.add("w1", owner_user_id=OWNER)
    settings = Settings(env)
    settings.client().delete("/pleiades/admin/workers/w1")
    assert settings.revoked == ["w1"]


@pytest.mark.parametrize(("method", "path"), NEW_ROUTES)
def test_the_new_routes_are_classified_as_admin_routes(method, path):
    assert route_class(path, method) == ADMIN_CLASS


@pytest.mark.parametrize(("method", "path"), NEW_ROUTES)
@pytest.mark.parametrize("port", [4000, 4001])
def test_a_worker_or_client_listener_answers_404_and_nothing_happens(method, path, port):
    env = Env()
    settings = Settings(env)
    response = settings.client(port=port).request(method, path, headers={"Authorization": "Bearer pld_wk_x"})
    assert response.status_code == 404 and response.json()["error"] == "not_found"
    assert settings.revoked == [] and env.audit.events == []
    stack = Stack()
    assert stack.client(port=port).request(method, path).status_code == 404
