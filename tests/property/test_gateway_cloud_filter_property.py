"""The Gateway drops cloud names.

For any announced model list, the models stored for the worker are exactly the announced models whose names do not
end in `:cloud` or `-cloud`. This holds for the hello and for a later `models` message, and the catalog callback
receives the same filtered list.

**Validates: Requirements 5.5**
"""

from __future__ import annotations

import asyncio
import json
from datetime import datetime, timezone

from fastapi import FastAPI
from hypothesis import given, settings, strategies as st
from starlette.testclient import TestClient

from server.workers.cloud import is_cloud_model
from server.workers.hub import WS_PATH, MemoryWorkerStateStore, WorkerHub, build_router
from server.workers.registry import MemoryWorkerStore, WorkerRegistry

_base = st.text(alphabet="abcdefg0123456789._/", min_size=1, max_size=10)
_name = st.one_of(
    _base,
    _base.map(lambda n: n + ":cloud"),
    _base.map(lambda n: n + "-cloud"),
    _base.map(lambda n: n + ":latest"),
    _base.map(lambda n: n + "cloud"),
    _base.map(lambda n: n + ":cloud:7b"),
)
_names = st.lists(_name, max_size=12, unique=True)


def _entry(name: str) -> dict:
    return {"name": name, "runtime": "ollama", "loaded": False, "max_concurrency": 1}


def _expected(names: list[str]) -> set[tuple[str, str]]:
    return {(n, "ollama") for n in names if not n.endswith((":cloud", "-cloud"))}


def _run(hello_names: list[str], later_names: list[str]) -> None:
    clock = lambda: datetime(2030, 1, 1, tzinfo=timezone.utc)  # noqa: E731
    registry = WorkerRegistry(MemoryWorkerStore(), clock=clock)
    store = MemoryWorkerStateStore()
    announced: list[list[str]] = []

    async def policy(worker):
        return {"models": []}

    async def on_announce(hello):
        announced.append([m.name for m in hello.models])

    hub = WorkerHub(
        registry, store, heartbeat_interval=15, policy_provider=policy, on_announce=on_announce, clock=clock, hello_timeout=2
    )
    app = FastAPI()
    app.include_router(build_router(hub))

    async def register():
        code = (await registry.create_code("admin")).code
        return await registry.register(code, "w1")

    reg = asyncio.run(register())
    hello = {
        "type": "hello",
        "capabilities": ["model_push", "auto_update", "timed_pause"],
        "version": "1.0",
        "runtimes": ["ollama"],
        "models": [_entry(n) for n in hello_names],
        "security": {"runtimes": {"ollama": {"ok": True}}},
        "mode": "strict",
        "hardware": {"gpus": []},
    }
    with TestClient(app) as client:
        with client.websocket_connect(WS_PATH, headers={"Authorization": f"Bearer {reg.token}"}) as ws:
            ws.send_text(json.dumps(hello))
            assert json.loads(ws.receive_text())["type"] == "policy"
            row = store.rows[reg.worker.id]
            assert set(row.models) == _expected(hello_names)
            assert announced[-1] == [n for n in hello_names if not is_cloud_model(n)]

            ws.send_text(json.dumps({"type": "models", "models": [_entry(n) for n in later_names]}))
            client.portal.call(asyncio.sleep, 0.05)
            assert set(row.models) == _expected(later_names)
            assert announced[-1] == [n for n in later_names if not is_cloud_model(n)]


@settings(max_examples=100, deadline=None)
@given(hello_names=_names, later_names=_names)
def test_gateway_stores_exactly_the_non_cloud_models(hello_names: list[str], later_names: list[str]) -> None:
    _run(hello_names, later_names)
