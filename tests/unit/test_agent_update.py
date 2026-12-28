"""Gateway side of the Worker_Agent auto-update: ``update_attempts``, the audit event, the hub hooks, the
``policy`` timings, the admin routes and the Bundle_Manifest version (spec worker-model-push-and-panel,
Requirements 7.4, 11.10-11.14).

The decisions themselves (``version_newer``, ``update_state``) are covered by
``tests/property/test_agent_update_property.py``.
"""

from __future__ import annotations

import asyncio
import functools
import json
from datetime import datetime, timedelta, timezone

import pytest
from fastapi import FastAPI
from starlette.testclient import TestClient

from server.app import PortRoutingMiddleware, route_class
from server.audit import AuditEvent, MemoryAuditLog
from server.errors import install_error_handlers
from server.workers import protocol as proto
from server.workers.agent_update import (
    AgentUpdateService,
    BundleManifestVersion,
    MemoryUpdateAttemptStore,
    PostgresUpdateAttemptStore,
)
from server.workers.agent_update_routes import FLEET_PATH, WORKER_PATH, build_router as build_update_router
from server.workers.hub import (
    WS_PATH,
    MemoryWorkerStateStore,
    WorkerHub,
    build_router,
    catalog_policy_provider,
    update_bound_seconds_from_env,
    update_check_seconds_from_env,
)
from server.workers.registry import MemoryWorkerStore, WorkerRegistry

CAPS = ["model_push", "auto_update", "timed_pause"]
HELLO = {
    "type": "hello", "version": "1.0.0", "capabilities": CAPS, "runtimes": ["ollama"],
    "models": [{"name": "model-a", "runtime": "ollama", "loaded": True, "max_concurrency": 1}],
    "security": {"runtimes": {"ollama": {"ok": True}}}, "mode": "strict", "hardware": {"gpus": []},
}  # fmt: skip


class Clock:
    def __init__(self) -> None:
        self.now = datetime(2030, 1, 1, tzinfo=timezone.utc)

    def __call__(self) -> datetime:
        self.now += timedelta(seconds=1)
        return self.now


class Setup:
    """A service on in-memory stores, with a manifest version the test can change."""

    def __init__(self, manifest: str | None = "1.1.0", *, enabled: bool = True) -> None:
        self.manifest = manifest
        self.audit = MemoryAuditLog()
        self.store = MemoryUpdateAttemptStore({"w1": "1.0.0"})
        self.service = AgentUpdateService(
            self.store, lambda: self.manifest, fleet_enabled=enabled, audit=self.audit, clock=Clock()
        )

    def status(self, state: str, target: str | None = "1.1.0", version: str | None = "1.0.0", **extra):
        message = {"type": "agent_update_status", "state": state, **({"target_version": target} if target else {}), **extra}
        asyncio.run(self.service.on_update_status("w1", version, proto.parse_agent_update_status(message)))

    def connected(self, version: str | None) -> None:
        asyncio.run(self.service.on_worker_connected("w1", version))

    def attempts(self):
        return asyncio.run(self.store.list_for("w1"))

    def events(self):
        return [e for e in self.audit.events if e.action == "worker.agent_update"]


# --- update_attempts and the audit event ------------------------------------------------------


def test_an_update_is_one_row_that_ends_as_current_and_writes_one_system_audit_event():
    s = Setup()
    s.status("updating")
    (row,) = s.attempts()
    assert row.state == "updating" and row.open and row.target_version == "1.1.0"
    assert s.events() == []  # the audit event is for the end of an attempt
    assert s.store.states["w1"] == "updating"
    s.status("current", result="updated", version="1.1.0")
    (row,) = s.attempts()
    assert row.state == "current" and not row.open and row.result_code == "updated"
    (event,) = s.events()
    assert (event.actor, event.target, event.result) == ("system", "w1", "success")
    assert event.details == {"target_version": "1.1.0", "state": "current", "agent_version": "1.1.0", "code": "updated"}
    assert s.store.states["w1"] == "current"


def test_a_failed_attempt_keeps_its_code_and_blocks_the_version_until_the_manifest_moves():
    s = Setup()
    s.status("failed", code="checksum_mismatch")
    (row,) = s.attempts()
    assert (row.state, row.result_code, row.open) == ("failed", "checksum_mismatch", False)
    assert s.events()[0].result == "failure" and s.events()[0].details["code"] == "checksum_mismatch"
    assert s.store.states["w1"] == "failed"
    s.manifest = "1.2.0"
    asyncio.run(s.service.refresh_state("w1", "1.0.0"))
    assert s.store.states["w1"] == "outdated"


def test_a_repeated_final_report_adds_no_row_and_no_second_event():
    s = Setup()
    s.status("updating")
    s.status("rolled_back", code="no_reconnect")
    s.status("rolled_back", code="no_reconnect")
    assert [a.state for a in s.attempts()] == ["rolled_back"] and len(s.events()) == 1


def test_a_report_without_a_target_is_stored_as_unknown():
    s = Setup()
    s.status("failed", target=None, code="swap_failed")
    assert s.attempts()[0].target_version == "unknown"


def test_a_hello_ends_an_attempt_that_was_still_updating():
    s = Setup()
    s.status("updating")
    s.connected("1.1.0")  # the new build came back before it reported
    assert s.attempts()[0].state == "current" and s.attempts()[0].result_code == "updated"
    s.status("current", version="1.1.0")  # its own report arrives later and changes nothing
    assert len(s.attempts()) == 1 and len(s.events()) == 1
    s = Setup()
    s.status("updating")
    s.connected("1.0.0")  # the old build came back: the update did not happen
    assert s.attempts()[0].state == "rolled_back" and s.attempts()[0].result_code == "no_reconnect"
    assert s.store.states["w1"] == "rolled_back" and s.events()[0].result == "failure"


def test_the_stored_state_follows_the_fleet_setting_and_the_manifest():
    assert asyncio.run(Setup(enabled=False).service.refresh_state("w1", "1.0.0")) == "disabled"
    assert asyncio.run(Setup().service.refresh_state("w1", "1.0.0")) == "outdated"
    assert asyncio.run(Setup().service.refresh_state("w1", "1.1.0")) == "current"
    assert asyncio.run(Setup(manifest=None).service.refresh_state("w1", "1.0.0")) == "current"
    assert asyncio.run(Setup().service.refresh_state("w1", None)) == "current"  # an unknown version is never outdated


def test_an_audit_failure_does_not_undo_the_attempt():
    s = Setup()

    async def broken(_event: AuditEvent) -> None:
        raise RuntimeError("audit down")

    s.service._audit = broken
    s.status("failed", code="signature_invalid")
    assert s.attempts()[0].state == "failed"


def test_summaries_are_computed_now_and_carry_the_last_attempt():
    s = Setup()
    s.status("failed", code="invalid_bundle")
    summary = asyncio.run(s.service.summary("w1", "1.0.0"))
    assert summary["update_state"] == "failed" and summary["outdated"] is True and summary["manifest_version"] == "1.1.0"
    assert summary["last_attempt"]["result_code"] == "invalid_bundle"
    s.manifest = "1.0.0"  # a manifest that is not newer: nothing is outdated, whatever the old attempt said
    assert asyncio.run(s.service.summary("w1", "1.0.0"))["update_state"] == "current"
    everyone = asyncio.run(s.service.summaries())
    assert set(everyone) == {"w1"} and everyone["w1"]["agent_version"] == "1.0.0"


# --- Bundle_Manifest version ------------------------------------------------------------------


def test_the_manifest_version_is_read_and_follows_the_file(tmp_path):
    read = BundleManifestVersion(tmp_path)
    assert read() is None  # no manifest yet
    (tmp_path / "manifest.json").write_text(json.dumps({"version": "1.1.0", "bundles": []}), "utf-8")
    assert read() == "1.1.0"
    (tmp_path / "manifest.json").write_text(json.dumps({"version": "1.2.0", "bundles": [], "x": 1}), "utf-8")
    assert read() == "1.2.0"
    (tmp_path / "manifest.json").write_text("not json", "utf-8")
    assert read() is None
    (tmp_path / "manifest.json").write_text(json.dumps({"version": 7}), "utf-8")
    assert read() is None


# --- the hub ----------------------------------------------------------------------------------


class HubEnv:
    def __init__(self, manifest: str = "1.1.0") -> None:
        self.manifest = manifest
        self.audit = MemoryAuditLog()
        self.clock = Clock()
        self.registry = WorkerRegistry(MemoryWorkerStore(), clock=self.clock)
        self.store = MemoryWorkerStateStore()
        self.attempts = MemoryUpdateAttemptStore()
        self.hub = WorkerHub(
            self.registry, self.store, heartbeat_interval=15, clock=self.clock, hello_timeout=0.5, audit=self.audit
        )  # fmt: skip
        self.service = AgentUpdateService(self.attempts, lambda: self.manifest, audit=self.audit, clock=self.clock)
        self.hub.attach_agent_updates(self.service)
        app = FastAPI()
        app.include_router(build_router(self.hub))
        self.client = TestClient(app)

    def call(self, fn, *args):
        return self.client.portal.call(functools.partial(fn, *args))

    def settle(self) -> None:
        self.client.portal.call(asyncio.sleep, 0.05)

    def register(self, name: str = "w1"):
        async def go():
            code = (await self.registry.create_code("admin")).code
            return await self.registry.register(code, name)

        return asyncio.run(go())

    def connect(self, token: str):
        return self.client.websocket_connect(WS_PATH, headers={"Authorization": f"Bearer {token}"})


@pytest.fixture()
def env():
    e = HubEnv()
    with e.client:
        yield e


def hello(ws, version: str = "1.0.0") -> None:
    ws.send_text(json.dumps({**HELLO, "version": version}))
    ws.send_text(json.dumps({"type": "ready", "capacity": 1}))


def test_the_hub_records_the_update_status_messages_of_a_worker(env):
    reg = env.register()
    wid = reg.worker.id
    with env.connect(reg.token) as ws:
        hello(ws)
        env.settle()
        assert env.call(env.attempts.latest, wid) is None
        ws.send_text(json.dumps({"type": "agent_update_status", "state": "updating", "target_version": "1.1.0"}))
        env.settle()
        row = env.call(env.attempts.latest, wid)
        assert (row.state, row.target_version, row.open) == ("updating", "1.1.0", True)
        ws.send_text(json.dumps({"type": "agent_update_status", "state": "failed", "target_version": "1.1.0", "code": "swap_failed"}))
        env.settle()
        row = env.call(env.attempts.latest, wid)
        assert (row.state, row.result_code, row.open) == ("failed", "swap_failed", False)
        assert env.attempts.states[wid] == "failed"
    assert [e.details["state"] for e in env.audit.events if e.action == "worker.agent_update"] == ["failed"]


def test_a_hello_stores_outdated_for_an_old_agent_and_current_for_a_new_one(env):
    reg = env.register()
    wid = reg.worker.id
    with env.connect(reg.token) as ws:
        hello(ws, "1.0.0")
        env.settle()
        assert env.attempts.states[wid] == "outdated"
    with env.connect(reg.token) as ws:
        hello(ws, "1.1.0")
        env.settle()
        assert env.attempts.states[wid] == "current"


def test_an_agent_that_comes_back_with_the_old_version_closes_the_update_as_rolled_back(env):
    reg = env.register()
    wid = reg.worker.id
    with env.connect(reg.token) as ws:
        hello(ws, "1.0.0")
        ws.send_text(json.dumps({"type": "agent_update_status", "state": "updating", "target_version": "1.1.0"}))
        env.settle()
    with env.connect(reg.token) as ws:
        hello(ws, "1.0.0")  # the helper rolled back
        env.settle()
        row = env.call(env.attempts.latest, wid)
        assert (row.state, row.result_code) == ("rolled_back", "no_reconnect")
        assert env.attempts.states[wid] == "rolled_back"


def test_a_malformed_update_status_closes_the_connection_like_any_bad_message(env):
    reg = env.register()
    with env.connect(reg.token) as ws:
        hello(ws)
        env.settle()
        ws.send_text(json.dumps({"type": "agent_update_status", "state": "exploded"}))
        env.settle()
    assert env.call(env.attempts.latest, reg.worker.id) is None


# --- the policy message -----------------------------------------------------------------------


def test_the_policy_carries_the_update_timings_only_when_the_gateway_sets_them():
    assert proto.policy_body([]) == {"models": [], "auto_update_enabled": True}
    body = proto.policy_body([], auto_update_enabled=False, update_check_seconds=900, update_bound_seconds=120)
    assert body == {"models": [], "auto_update_enabled": False, "update_check_seconds": 900, "update_bound_seconds": 120}

    class Catalog:
        async def list_models(self):
            return []

    provide = catalog_policy_provider(Catalog(), update_check_seconds=600, update_bound_seconds=300)
    sent = asyncio.run(provide(None))
    assert sent["update_check_seconds"] == 600 and sent["update_bound_seconds"] == 300


@pytest.mark.parametrize(
    ("value", "check", "bound"),
    [(None, None, None), ("", None, None), ("abc", None, None), ("30", None, None), ("900", 900, 900), ("7200", 7200, None),
     ("999999999", None, None), ("-5", None, None), ("\u0661\u0662\u0663", None, None)],
)  # fmt: skip
def test_the_timings_come_from_the_environment_inside_their_limits(value, check, bound):
    env = {} if value is None else {"PLEIADES_AUTO_UPDATE_CHECK_SECONDS": value, "PLEIADES_AUTO_UPDATE_BOUND_SECONDS": value}
    assert update_check_seconds_from_env(env) == check
    assert update_bound_seconds_from_env(env) == bound


# --- admin routes -----------------------------------------------------------------------------

PORTS = {4000: "client", 4001: "worker", 4002: "admin"}


def make_routes(s: Setup, port: int = 4002) -> TestClient:
    async def admin() -> str:
        return "admin@example"

    app = FastAPI()
    app.include_router(build_update_router(s.service, admin_dependency=admin))
    install_error_handlers(app)
    app.add_middleware(PortRoutingMiddleware, port_to_listener=PORTS)
    return TestClient(app, base_url=f"http://testserver:{port}")


def test_the_fleet_route_lists_every_worker_with_its_update_fields():
    s = Setup()
    s.status("failed", code="invalid_bundle")
    body = make_routes(s).get(FLEET_PATH).json()
    assert body["manifest_version"] == "1.1.0" and body["auto_update_enabled"] is True
    (worker,) = body["workers"]
    assert worker["worker_id"] == "w1" and worker["update_state"] == "failed" and worker["outdated"] is True
    assert worker["last_attempt"]["result_code"] == "invalid_bundle"


def test_the_worker_route_adds_the_attempt_history_and_answers_404_for_an_unknown_worker():
    s = Setup()
    s.status("updating")
    client = make_routes(s)
    body = client.get(WORKER_PATH.format(worker_id="w1")).json()
    assert body["update_state"] == "updating" and [a["state"] for a in body["attempts"]] == ["updating"]
    missing = client.get(WORKER_PATH.format(worker_id="nope"))
    assert missing.status_code == 404 and missing.json()["error"] == "worker_not_found"


def test_the_routes_are_admin_routes_and_the_worker_listener_does_not_answer_them():
    for path in (FLEET_PATH, WORKER_PATH.format(worker_id="w1")):
        assert route_class(path, "GET") == "admin"
        assert make_routes(Setup(), port=4001).get(path).status_code == 404
        assert make_routes(Setup(), port=4000).get(path).status_code == 404
        assert make_routes(Setup(), port=4002).get(path).status_code == 200


# --- PostgreSQL -------------------------------------------------------------------------------


def test_the_postgres_store_keeps_attempts_and_the_state_of_a_worker(database_url):
    from sqlalchemy import create_engine, text

    from server.database import sqlalchemy_url, upgrade

    upgrade(database_url)
    engine = create_engine(sqlalchemy_url(database_url))
    with engine.begin() as conn:
        conn.execute(text("INSERT INTO pleiades.workers (id, name, agent_version) VALUES ('w1', 'w1', '1.0.0'), ('w2', 'w2', NULL)"))
        conn.execute(text("INSERT INTO pleiades.workers (id, name, state, agent_version) VALUES ('w3', 'w3', 'revoked', '0.9')"))
    store = PostgresUpdateAttemptStore(database_url)
    audit = MemoryAuditLog()
    manifest = {"v": "1.1.0"}
    service = AgentUpdateService(store, lambda: manifest["v"], audit=audit)

    async def scenario():
        await service.on_update_status("w1", "1.0.0", proto.parse_agent_update_status({"state": "updating", "target_version": "1.1.0"}))
        open_row = await store.latest("w1")
        assert open_row is not None and open_row.open and open_row.state == "updating"
        await service.on_update_status(
            "w1", "1.0.0", proto.parse_agent_update_status({"state": "rolled_back", "target_version": "1.1.0", "code": "no_reconnect"})
        )
        await service.on_update_status(
            "w1", "1.0.0", proto.parse_agent_update_status({"state": "rolled_back", "target_version": "1.1.0", "code": "no_reconnect"})
        )
        rows = await store.list_for("w1")
        assert [(r.state, r.result_code, r.open) for r in rows] == [("rolled_back", "no_reconnect", False)]
        assert (await store.latest_for("w1", "1.1.0")).id == rows[0].id
        assert (await store.latest_for("w1", "9.9.9")) is None
        assert set((await store.worker_versions())) == {"w1", "w2"}  # revoked workers are not listed
        assert set((await store.latest_by_worker())) == {"w1"}
        return await service.summaries()

    summaries = asyncio.run(scenario())
    assert summaries["w1"]["update_state"] == "rolled_back" and summaries["w2"]["update_state"] == "current"
    with engine.connect() as conn:
        assert conn.execute(text("SELECT update_state FROM pleiades.workers WHERE id = 'w1'")).scalar() == "rolled_back"
    assert len([e for e in audit.events if e.action == "worker.agent_update"]) == 1
    engine.dispose()
