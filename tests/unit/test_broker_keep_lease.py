"""A connected worker that has produced no chunk yet (model load, long prompt) must keep its lease."""
from __future__ import annotations
import asyncio
import time
from server.provider.broker import JobBroker, _Live
class _Hub:
    def __init__(self, connected: list[str]) -> None:
        self._connected = connected
    def add_job_listener(self, listener) -> None:
        pass
    def connected(self) -> list[str]:
        return self._connected
class _Queue:
    lease_seconds = 30.0
    def __init__(self) -> None:
        self.renewed: list[tuple[str, str]] = []
    async def renew_lease(self, job_id: str, worker_id: str) -> bool:
        self.renewed.append((job_id, worker_id))
        return True
def _live(worker_id: str | None, renewed_ago: float) -> _Live:
    live = _Live("job-1")
    live.worker_id = worker_id
    live.last_renewed = time.monotonic() - renewed_ago
    return live
def _broker(connected: list[str]) -> tuple[JobBroker, _Queue]:
    queue = _Queue()
    return JobBroker(queue, _Hub(connected), job_timeout=5, poll_interval=0.05), queue
def test_lease_is_renewed_while_the_worker_is_connected_and_silent() -> None:
    broker, queue = _broker(["w1"])
    asyncio.run(broker._keep_lease(_live("w1", renewed_ago=11)))  # more than a third of the lease ago
    assert queue.renewed == [("job-1", "w1")]
def test_renewal_is_throttled_to_a_third_of_the_lease() -> None:
    broker, queue = _broker(["w1"])
    live = _live("w1", renewed_ago=1)
    asyncio.run(broker._keep_lease(live))
    assert queue.renewed == []
def test_lease_is_not_renewed_when_the_worker_is_gone() -> None:
    broker, queue = _broker([])
    asyncio.run(broker._keep_lease(_live("w1", renewed_ago=60)))
    assert queue.renewed == []
def test_lease_is_not_renewed_for_a_job_without_a_worker() -> None:
    broker, queue = _broker(["w1"])
    asyncio.run(broker._keep_lease(_live(None, renewed_ago=60)))
    assert queue.renewed == []
