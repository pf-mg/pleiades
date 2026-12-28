"""Hub and Fit_Status: ``model_fit`` after hello and the ``offloaded`` mark from heartbeat ``loaded``.

"""

from __future__ import annotations

import asyncio
import json
from types import SimpleNamespace

from fastapi import FastAPI
from starlette.testclient import TestClient

from server.governance.allocation import Gpu, MemoryHardwareDirectory, WorkerHardware
from server.governance.fit import OFFLOADED, FitService, MemoryFitStore
from server.workers.hub import WS_PATH, MemoryWorkerStateStore, WorkerHub, build_router
from server.workers.registry import MemoryWorkerStore, WorkerRegistry

HELLO = {
    "type": "hello",
    "capabilities": ["model_push", "auto_update", "timed_pause"],
    "version": "1.0",
    "runtimes": ["ollama"],
    "models": [
        {"name": "small", "runtime": "ollama", "max_concurrency": 1},
        {"name": "big", "runtime": "ollama", "max_concurrency": 1},
    ],
    "security": {"runtimes": {"ollama": {"ok": True}}},
    "mode": "strict",
    "hardware": {"gpus": [{"name": "GPU", "vram_total_gb": 12, "vram_free_gb": 12}]},
}


class _Profiles:
    async def get_profile(self, model):
        figures = {"small": 5.0, "big": 40.0}
        return SimpleNamespace(vram_gb={"ollama": figures[model]}, quantization=None)


class _Store(MemoryWorkerStateStore):
    """Re-inserts the fit rows on hello, as the Postgres store does with ``worker_models``."""

    def __init__(self, fit_store: MemoryFitStore) -> None:
        super().__init__()
        self.fit_store = fit_store

    async def connect(self, worker_id, hello, now):
        ok = await super().connect(worker_id, hello, now)
        self.fit_store.set_models(worker_id, [(m.name, m.runtime) for m in hello.models])
        return ok


    async def set_models(self, worker_id, models):
        await super().set_models(worker_id, models)
        self.fit_store.set_models(worker_id, [(m.name, m.runtime) for m in models])


def _setup():
    registry = WorkerRegistry(MemoryWorkerStore())
    fit_store = MemoryFitStore()
    fit = FitService(fit_store, _Profiles(), None)
    hub = WorkerHub(registry, _Store(fit_store), hello_timeout=0.5, fit=fit)
    app = FastAPI()
    app.include_router(build_router(hub))
    code = asyncio.run(registry.create_code("admin")).code
    reg = asyncio.run(registry.register(code, "w1"))
    fit._hardware = MemoryHardwareDirectory([WorkerHardware(reg.worker.id, (Gpu("GPU", 12, 12),))])
    return TestClient(app), hub, fit, reg


def test_model_fit_after_hello_and_offloaded_from_heartbeat() -> None:
    client, hub, fit, reg = _setup()
    with client, client.websocket_connect(WS_PATH, headers={"Authorization": f"Bearer {reg.token}"}) as ws:
        ws.send_text(json.dumps(HELLO))
        fit_msg = json.loads(ws.receive_text())
        assert fit_msg["type"] == "model_fit" and fit_msg["usable_gb"] == 12
        assert {m["model"]: m["status"] for m in fit_msg["models"]} == {"small": "fits", "big": "too_large"}
        assert json.loads(ws.receive_text())["type"] == "pause_state"

        ws.send_text(
            json.dumps({"type": "heartbeat", "loaded": [{"name": "small", "size_bytes": 100, "size_vram_bytes": 60}]})
        )
        updated = json.loads(ws.receive_text())
        assert updated["type"] == "model_fit"
        assert {m["model"]: m["status"] for m in updated["models"]}["small"] == OFFLOADED


def test_model_fit_after_models_message() -> None:
    client, hub, fit, reg = _setup()
    with client, client.websocket_connect(WS_PATH, headers={"Authorization": f"Bearer {reg.token}"}) as ws:
        ws.send_text(json.dumps(HELLO))
        json.loads(ws.receive_text())
        assert json.loads(ws.receive_text())["type"] == "pause_state"
        ws.send_text(json.dumps({"type": "models", "models": [{"name": "small", "runtime": "ollama"}]}))
        msg = json.loads(ws.receive_text())
        assert msg["type"] == "model_fit"
        assert {m["model"]: m["status"] for m in msg["models"]} == {"small": "fits"}


def test_full_residency_in_heartbeat_does_not_mark_offloaded() -> None:
    client, hub, fit, reg = _setup()
    with client, client.websocket_connect(WS_PATH, headers={"Authorization": f"Bearer {reg.token}"}) as ws:
        ws.send_text(json.dumps(HELLO))
        json.loads(ws.receive_text())
        ws.send_text(
            json.dumps({"type": "heartbeat", "loaded": [{"name": "small", "size_bytes": 100, "size_vram_bytes": 100}]})
        )
        ws.send_text(json.dumps({"type": "ready", "capacity": 2}))
        client.portal.call(asyncio.sleep, 0.05)
        rows = client.portal.call(fit.list_for, reg.worker.id)
        assert {r.model: r.status for r in rows}["small"] == "fits"


class _FailingFit(FitService):
    async def refresh(self, worker_id):
        raise RuntimeError("fit boom")

    async def list_for(self, worker_id):
        raise RuntimeError("fit boom")

    async def mark_offloaded(self, worker_id, model, residency=None, reason=""):
        raise RuntimeError("fit boom")


def test_fit_errors_do_not_drop_the_connection() -> None:
    client, hub, fit, reg = _setup()
    hub._fit = _FailingFit(fit._store, _Profiles(), fit._hardware)
    with client, client.websocket_connect(WS_PATH, headers={"Authorization": f"Bearer {reg.token}"}) as ws:
        ws.send_text(json.dumps(HELLO))  # fit refresh fails: no model_fit, no close
        ws.send_text(
            json.dumps({"type": "heartbeat", "loaded": [{"name": "small", "size_bytes": 100, "size_vram_bytes": 10}]})
        )
        ws.send_text(json.dumps({"type": "models", "models": [{"name": "small", "runtime": "ollama"}]}))
        ws.send_text(json.dumps({"type": "ready", "capacity": 3}))
        client.portal.call(asyncio.sleep, 0.1)
        assert hub.capacity(reg.worker.id) == 3
