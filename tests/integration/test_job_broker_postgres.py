"""Provider broker, job queue and worker hub together, against a real PostgreSQL (a throwaway database).

A fake worker speaks the WebSocket protocol and produces a known text.
"""

from __future__ import annotations

import asyncio
import json

import pytest

sqlalchemy = pytest.importorskip("sqlalchemy")
from fastapi import FastAPI  # noqa: E402
from sqlalchemy import create_engine, text  # noqa: E402
from starlette.testclient import TestClient  # noqa: E402

from server.database import sqlalchemy_url, upgrade  # noqa: E402
from server.provider.broker import Delta, Finished, JobBroker, JobFailed  # noqa: E402
from server.scheduler.queue import PostgresJobQueue  # noqa: E402
from server.workers.hub import WS_PATH, PostgresWorkerStateStore, WorkerHub, build_router  # noqa: E402
from server.workers.registry import PostgresWorkerStore, WorkerRegistry  # noqa: E402

HELLO = {
    "type": "hello",
    "models": [{"name": "model-a", "runtime": "ollama", "max_concurrency": 2}],
    "security": {"runtimes": {"ollama": {"ok": True}}},
    "mode": "strict",
    "hardware": {"gpus": []},
}
PAYLOAD = {"messages": [{"role": "user", "content": "hi"}], "params": {"temperature": 0.2}}


class Env:
    def __init__(self, database_url: str) -> None:
        upgrade(database_url)
        self.engine = create_engine(sqlalchemy_url(database_url))
        self.registry = WorkerRegistry(PostgresWorkerStore(database_url))
        self.queue = PostgresJobQueue(database_url, lease_seconds=30)
        self.hub = WorkerHub(self.registry, PostgresWorkerStateStore(database_url), hello_timeout=2)
        self.broker = JobBroker(self.queue, self.hub, job_timeout=10, poll_interval=0.2, dispatch_interval=0.1)
        app = FastAPI()
        app.include_router(build_router(self.hub))
        self.client = TestClient(app)

    def register(self, name: str):
        async def go():
            return await self.registry.register((await self.registry.create_code("admin")).code, name)

        return asyncio.run(go())

    def connect(self, token: str):
        return self.client.websocket_connect(WS_PATH, headers={"Authorization": f"Bearer {token}"})

    def start(self, ws) -> None:
        ws.send_text(json.dumps(HELLO))
        ws.send_text(json.dumps({"type": "ready", "capacity": 2}))

    def collect(self, stream: bool = True):
        """Run one request in the server loop. Returns a future of the list of pieces, or the failure."""

        async def consume():
            try:
                return [p async for p in self.broker.submit("user-1", "model-a", PAYLOAD, stream=stream)]
            except JobFailed as exc:
                return exc

        return self.client.portal.start_task_soon(consume)

    def job(self):
        with self.engine.connect() as conn:
            return conn.execute(text('SELECT state, worker_id, attempt, usage, error_code FROM "pleiades"."jobs"')).one()

    def close(self) -> None:
        self.queue.dispose()
        self.engine.dispose()


@pytest.fixture()
def env(database_url):
    environment = Env(database_url)
    with environment.client:
        task = environment.client.portal.start_task_soon(environment.broker.run)
        yield environment
        task.cancel()
    environment.close()


def send(ws, **message) -> None:
    ws.send_text(json.dumps(message))


def test_streams_exactly_what_the_worker_generated(env):
    reg = env.register("w1")
    with env.connect(reg.token) as ws:
        env.start(ws)
        result = env.collect()
        assign = json.loads(ws.receive_text())
        assert assign["type"] == "assign" and assign["model"] == "model-a"
        assert assign["messages"] == PAYLOAD["messages"] and assign["params"] == PAYLOAD["params"]
        send(ws, type="chunk", job_id=assign["job_id"], seq=0, reasoning_delta="think ")
        send(ws, type="chunk", job_id=assign["job_id"], seq=1, delta="Hel")
        send(ws, type="chunk", job_id=assign["job_id"], seq=1, delta="DUPLICATE")
        send(ws, type="chunk", job_id=assign["job_id"], seq=2, delta="lo")
        send(ws, type="done", job_id=assign["job_id"], finish_reason="stop", usage={"prompt_tokens": 7, "completion_tokens": 3})
        pieces = result.result(timeout=10)
    assert pieces == [Delta("", "think "), Delta("Hel", ""), Delta("lo", ""), Finished("stop", 7, 3, reg.worker.id)]
    job = env.job()
    assert job.state == "done" and job.usage == {"prompt_tokens": 7, "completion_tokens": 3, "finish_reason": "stop"}


def test_events_from_another_worker_are_ignored(env):
    owner, intruder = env.register("w1"), env.register("w2")
    with env.connect(owner.token) as ws, env.connect(intruder.token) as other:
        env.start(ws)
        result = env.collect()
        assign = json.loads(ws.receive_text())
        env.start(other)
        send(other, type="chunk", job_id=assign["job_id"], seq=0, delta="forged")
        send(other, type="done", job_id=assign["job_id"], finish_reason="stop", usage={})
        send(ws, type="chunk", job_id=assign["job_id"], seq=0, delta="real")
        send(ws, type="done", job_id=assign["job_id"], finish_reason="stop", usage={"prompt_tokens": 1, "completion_tokens": 1})
        pieces = result.result(timeout=10)
    assert pieces == [Delta("real", ""), Finished("stop", 1, 1, owner.worker.id)]


def test_error_before_output_is_retried_by_the_queue(env):
    reg = env.register("w1")
    with env.connect(reg.token) as ws:
        env.start(ws)
        result = env.collect()
        assign = json.loads(ws.receive_text())
        send(ws, type="error", job_id=assign["job_id"], code="runtime_unavailable", retryable=True)
        deadline_job = env.job()
        while deadline_job.attempt == 0:
            deadline_job = env.job()
        assert deadline_job.state == "queued" and deadline_job.error_code == "runtime_unavailable"
        assert not result.done()


def test_non_retryable_error_fails_the_request(env):
    reg = env.register("w1")
    with env.connect(reg.token) as ws:
        env.start(ws)
        result = env.collect()
        assign = json.loads(ws.receive_text())
        send(ws, type="error", job_id=assign["job_id"], code="context_length_exceeded", retryable=False)
        failure = result.result(timeout=10)
    assert isinstance(failure, JobFailed) and failure.code == "context_length_exceeded" and failure.status_code == 400
    assert env.job().state == "failed"


def test_closing_the_request_cancels_the_job_on_the_worker(env):
    reg = env.register("w1")
    with env.connect(reg.token) as ws:
        env.start(ws)
        result = env.collect()
        assign = json.loads(ws.receive_text())
        send(ws, type="chunk", job_id=assign["job_id"], seq=0, delta="partial")
        result.cancel()
        assert json.loads(ws.receive_text()) == {"type": "cancel", "job_id": assign["job_id"]}
    assert env.job().state == "cancelled"


def test_worker_lost_after_output_fails_instead_of_repeating_text(env):
    reg = env.register("w1")
    with env.connect(reg.token) as ws:
        env.start(ws)
        result = env.collect()
        assign = json.loads(ws.receive_text())
        send(ws, type="chunk", job_id=assign["job_id"], seq=0, delta="partial")
    failure = result.result(timeout=10)
    assert isinstance(failure, JobFailed) and failure.code == "worker_lost"
