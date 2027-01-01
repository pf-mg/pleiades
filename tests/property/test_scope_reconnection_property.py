"""The Use_Scope survives reconnection.

For any sequence of `hello` and `models` messages, over any number of connections, the authorized models stored for
a worker (`worker_model_scope`, `MemoryWorkerStateStore.scope`) are the same before and after processing them. The
hub only reads the scope; announcing models never writes it.

**Validates: Requirements 6.4**
"""

from __future__ import annotations

import asyncio
import copy
import json
from datetime import datetime, timezone

from fastapi import FastAPI
from hypothesis import given, settings, strategies as st
from starlette.testclient import TestClient

from server.workers.hub import WS_PATH, MemoryWorkerStateStore, WorkerHub, build_router
from server.workers.registry import MemoryWorkerStore, WorkerRegistry

_name = st.text(alphabet="abcdefg0123456789._", min_size=1, max_size=8)
_names = st.lists(_name, max_size=6, unique=True)
_scope = st.sets(_name, max_size=6)
# One connection: the models of its hello, then the models of each later `models` message.
_connection = st.tuples(_names, st.lists(_names, max_size=3))
_connections = st.lists(_connection, min_size=1, max_size=3)


def _entry(name: str) -> dict:
    return {"name": name, "runtime": "ollama", "loaded": False, "max_concurrency": 1}


def _run(scope: set[str], connections: list[tuple[list[str], list[list[str]]]]) -> None:
    clock = lambda: datetime(2030, 1, 1, tzinfo=timezone.utc)  # noqa: E731
    registry = WorkerRegistry(MemoryWorkerStore(), clock=clock)
    store = MemoryWorkerStateStore()

    async def policy(worker):
        return {"models": []}

    hub = WorkerHub(registry, store, heartbeat_interval=15, policy_provider=policy, clock=clock, hello_timeout=2)
    app = FastAPI()
    app.include_router(build_router(hub))

    async def register():
        code = (await registry.create_code("admin")).code
        return await registry.register(code, "w1")

    reg = asyncio.run(register())
    worker_id = reg.worker.id
    store.scope[worker_id] = set(scope)
    before = copy.deepcopy(store.scope)

    with TestClient(app) as client:
        for hello_names, later in connections:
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
            with client.websocket_connect(WS_PATH, headers={"Authorization": f"Bearer {reg.token}"}) as ws:
                ws.send_text(json.dumps(hello))
                assert json.loads(ws.receive_text())["type"] == "policy"
                for names in later:
                    ws.send_text(json.dumps({"type": "models", "models": [_entry(n) for n in names]}))
                    client.portal.call(asyncio.sleep, 0.02)
                assert store.scope == before
            client.portal.call(asyncio.sleep, 0.02)

    assert store.scope == before
    assert store.scope[worker_id] == scope


@settings(max_examples=100, deadline=None)
@given(scope=_scope, connections=_connections)
def test_scope_is_unchanged_by_hello_and_models(
    scope: set[str], connections: list[tuple[list[str], list[list[str]]]]
) -> None:
    _run(scope, connections)
