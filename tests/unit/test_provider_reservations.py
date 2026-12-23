"""The provider settles, partially charges or releases the admission reservation, and reports the real usage."""
from __future__ import annotations

import asyncio
from datetime import datetime, timezone
from typing import Any, Optional

import pytest
from hypothesis import given, settings, strategies as st

pytest.importorskip("litellm", reason="gateway package not installed in this environment")
from litellm.types.utils import ModelResponse  # noqa: E402

from server.provider.broker import Delta, Finished, JobBroker, set_active_broker  # noqa: E402
from server.provider.provider import PleiadesProvider, ProviderNotReady, requester_subject, reservation_id_of  # noqa: E402
from server.quotas.admission import NORMAL, RESERVATION_KEY, Admission  # noqa: E402
from server.quotas.ledger import MemoryUsageStore, UsageLedger  # noqa: E402
from server.quotas.meter import UsageMeter, forget_weighted, peek_weighted, set_active_meter  # noqa: E402
from server.quotas.reservations import (  # noqa: E402
    HELD,
    PARTIAL_SETTLED,
    RELEASED,
    SETTLED,
    MemoryReservationStore,
    prompt_token_estimate,
)
from server.scheduler.queue import Job, JobStatus, PreemptionSnapshot  # noqa: E402
from server.workers import protocol as proto  # noqa: E402
from server.workers.protocol import JobEvent  # noqa: E402

NOW = datetime(2030, 5, 15, 15, 0, tzinfo=timezone.utc)
USER = "11111111-1111-4111-8111-111111111111"
EMAIL = "person" + chr(64) + "example.test"
MESSAGES = [{"role": "user", "content": "hello there"}]


def admit_all(settled, held_total, held_count):
    return Admission(NORMAL, 0)


@pytest.fixture(autouse=True)
def _reset():
    yield
    set_active_meter(None)
    set_active_broker(None)


def install_meter(store=None, multiplier=2.0):
    reservations = store or MemoryReservationStore()
    usage = MemoryUsageStore()

    async def multiplier_of(model):
        return multiplier

    async def owner_of(worker_id):
        return None

    meter = UsageMeter(UsageLedger(usage), multiplier_of, owner_of, lambda: NOW, reservations=reservations)
    set_active_meter(meter)
    return reservations, usage


async def reserve(reservations, estimate=1000.0):
    return (await reservations.reserve(USER, estimate, admit_all, NOW)).reservation_id


def params(reservation_id=None):
    metadata: dict[str, Any] = {"user_api_key_user_id": USER, "user_api_key_user_email": EMAIL}
    if reservation_id is not None:
        metadata[RESERVATION_KEY] = reservation_id
    return {"optional_params": {}, "litellm_params": {"metadata": metadata, "litellm_call_id": "call-1"}}


# -- identity and metadata --


def test_requester_subject_returns_user_id_and_email_and_never_takes_the_id_from_the_client():
    meta = {"metadata": {"user_api_key_user_id": USER.upper(), "user_api_key_user_email": EMAIL}}
    assert requester_subject(meta, {"user": "other"}) == (USER, EMAIL)
    # An e-mail in the id fields is not a User_Id; the client-supplied ``user`` fills only the label.
    assert requester_subject({"metadata": {"user_api_key_user_id": EMAIL}}, {"user": "label"}) == ("", "label")
    assert requester_subject(None, {}) == ("", "")


def test_reservation_id_is_read_from_the_metadata_and_only_as_a_whole_number():
    assert reservation_id_of({"metadata": {RESERVATION_KEY: 7}}) == 7
    assert reservation_id_of({"litellm_metadata": {RESERVATION_KEY: 8}}) == 8
    assert reservation_id_of({"metadata": {RESERVATION_KEY: True}}) is None
    assert reservation_id_of({"metadata": {RESERVATION_KEY: "7"}}) is None
    assert reservation_id_of(None) is None


# -- Property 13 --


class Scripted(PleiadesProvider):
    def __init__(self, finished: Finished) -> None:
        self.finished = finished

    def _pieces(self, *args, **kwargs):
        async def gen():
            yield Delta("x", "")
            yield self.finished

        return gen()


@settings(max_examples=60, deadline=None)
@given(
    estimate=st.floats(min_value=0, max_value=1e9, allow_nan=False),
    prompt=st.integers(min_value=0, max_value=100_000),
    completion=st.integers(min_value=0, max_value=100_000),
    multiplier=st.sampled_from([0.5, 1.0, 2.0, 4.0]),
    stream=st.booleans(),
)
def test_reported_usage_is_the_real_tokens_whatever_the_reservation_estimate(estimate, prompt, completion, multiplier, stream):
    """**Validates: Requirements 5.17**"""
    reservations, _ = install_meter(multiplier=multiplier)
    expected = (prompt + completion) * multiplier
    provider = Scripted(Finished("stop", prompt, completion, None))

    async def scenario():
        rid = await reserve(reservations, estimate)
        kwargs = params(rid)
        if stream:
            pieces = [p async for p in provider.astreaming("m", MESSAGES, **kwargs)]
            return pieces, peek_weighted("call-1")
        response = await provider.acompletion("m", MESSAGES, model_response=ModelResponse(), **kwargs)
        return response, getattr(response.usage, "pleiades", None)

    try:
        first, reported = asyncio.run(scenario())
    finally:
        forget_weighted("call-1")
    row = reservations.usage_rows[0]
    assert row.weighted_tokens == expected and reservations.rows()[0].state == SETTLED
    assert (reported if stream else reported["weighted_tokens"]) == expected


# -- cancellation, timeout and failure paths through the real broker --


class _Queue:
    lease_seconds = 30.0

    def __init__(self) -> None:
        self.jobs: dict[str, Job] = {}
        self.claimed: set[str] = set()

    async def enqueue(self, job_id, email, model, payload=None, *, priority=0, stream=False, **_: Any) -> None:
        self.jobs[job_id] = Job(job_id, email, model, priority, 0, stream, dict(payload or {}))

    async def claim_next(self, worker_id: str, capacity: int) -> Optional[Job]:
        for job_id, job in self.jobs.items():
            if job_id not in self.claimed:
                self.claimed.add(job_id)
                return job
        return None

    async def mark_running(self, job_id, worker_id) -> bool:
        return True

    async def renew_lease(self, job_id, worker_id) -> bool:
        return True

    async def complete(self, job_id, worker_id, finish_reason, usage) -> bool:
        return True

    async def cancel(self, job_id: str) -> Optional[str]:
        return None

    async def status(self, job_id: str) -> Optional[JobStatus]:
        return JobStatus("running", "w1", None)

    async def preemption_snapshot(self, capacities) -> PreemptionSnapshot:
        return PreemptionSnapshot((), (), ())

    async def save_checkpoint(self, *args) -> None:
        return None

    async def load_checkpoint(self, job_id):
        return None

    async def purge_checkpoints(self, job_id: str) -> None:
        return None


class _Hub:
    def __init__(self, chunks: list[str]) -> None:
        self.chunks = chunks
        self.listener = None
        self.tasks: list[asyncio.Task] = []

    def add_job_listener(self, listener) -> None:
        self.listener = listener

    def connected(self) -> list[str]:
        return ["w1"] if self.chunks else []

    def capacity(self, worker_id: str) -> int:
        return 4

    async def send(self, worker_id: str, message: dict[str, Any]) -> bool:
        if message["type"] == proto.ASSIGN:
            self.tasks.append(asyncio.ensure_future(self._play(message["job_id"])))
        return True

    async def _play(self, job_id: str) -> None:
        for seq, delta in enumerate(self.chunks):
            await self.listener(JobEvent(proto.CHUNK, "w1", job_id, {"seq": seq, "delta": delta, "reasoning_delta": ""}))


async def run_stream(reservations, chunks, *, stop_after=None, job_timeout=5.0):
    hub = _Hub(chunks)
    broker = JobBroker(_Queue(), hub, job_timeout=job_timeout, poll_interval=0.02, dispatch_interval=0.01)  # type: ignore[arg-type]
    set_active_broker(broker)
    runner = asyncio.ensure_future(broker.run())
    rid = await reserve(reservations)
    stream = PleiadesProvider().astreaming("m", MESSAGES, **params(rid))
    error = None
    try:
        seen = 0
        async for _ in stream:
            seen += 1
            if stop_after is not None and seen >= stop_after:
                break
    except Exception as exc:  # noqa: BLE001
        error = exc
    finally:
        await stream.aclose()
        runner.cancel()
        await asyncio.gather(runner, *hub.tasks, return_exceptions=True)
    return error


def test_client_closing_after_output_is_charged_a_partial_charge():
    reservations, _ = install_meter()
    asyncio.run(run_stream(reservations, ["abcdef"], stop_after=1))
    assert reservations.rows()[0].state == PARTIAL_SETTLED
    row = reservations.usage_rows[0]
    prompt = prompt_token_estimate(MESSAGES)
    assert row.partial is True and row.weighted_tokens == (prompt + 2) * 2.0  # 6 bytes / 3
    assert row.user_id == USER and row.email == EMAIL


def test_timeout_after_output_is_charged_a_partial_charge():
    reservations, _ = install_meter()
    error = asyncio.run(run_stream(reservations, ["abc"], job_timeout=0.3))
    assert getattr(error, "status_code", None) == 504
    assert reservations.rows()[0].state == PARTIAL_SETTLED and len(reservations.usage_rows) == 1


def test_failure_before_any_output_releases_the_reservation_without_usage():
    reservations, _ = install_meter()
    error = asyncio.run(run_stream(reservations, [], job_timeout=0.2))
    assert error is not None
    assert reservations.rows()[0].state == RELEASED and reservations.usage_rows == []


def test_client_closing_before_the_first_chunk_releases_the_reservation():
    reservations, _ = install_meter()

    async def scenario():
        broker = JobBroker(_Queue(), _Hub([]), job_timeout=5, poll_interval=0.02)  # type: ignore[arg-type]
        set_active_broker(broker)
        rid = await reserve(reservations)
        stream = PleiadesProvider().astreaming("m", MESSAGES, **params(rid))
        task = asyncio.ensure_future(stream.__anext__())
        await asyncio.sleep(0.1)
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        await stream.aclose()

    asyncio.run(scenario())
    assert reservations.rows()[0].state == RELEASED and reservations.usage_rows == []


def test_provider_without_a_broker_releases_the_reservation_and_answers_503():
    reservations, _ = install_meter()

    async def scenario():
        rid = await reserve(reservations)
        with pytest.raises(ProviderNotReady):
            [p async for p in PleiadesProvider().astreaming("m", MESSAGES, **params(rid))]

    asyncio.run(scenario())
    assert reservations.rows()[0].state == RELEASED


# -- 7.5: a failure to write the settlement --


def test_settlement_write_failure_leaves_the_reservation_held_and_the_answer_goes_out(caplog):
    class Broken(MemoryReservationStore):
        async def settle(self, *args, **kwargs):
            raise RuntimeError("database down")

    reservations, _ = install_meter(Broken())

    async def scenario():
        rid = await reserve(reservations)
        response = await Scripted(Finished("stop", 4, 6, None)).acompletion(
            "m", MESSAGES, model_response=ModelResponse(), **params(rid)
        )
        return response

    response = asyncio.run(scenario())
    assert response.usage.pleiades["weighted_tokens"] == 20.0
    assert reservations.rows()[0].state == HELD and "could not be recorded" in caplog.text


def test_partial_charge_write_failure_leaves_the_reservation_held(caplog):
    class Broken(MemoryReservationStore):
        async def settle(self, *args, **kwargs):
            raise RuntimeError("database down")

    reservations, _ = install_meter(Broken())
    asyncio.run(run_stream(reservations, ["abcdef"], stop_after=1))
    assert reservations.rows()[0].state == HELD and "could not be recorded" in caplog.text

