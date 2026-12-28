"""Streaming delivers exactly what the runtime generated.

*For any* sequence of chunks a worker sends for a job (text and reasoning pieces, with or without repeated
``seq`` replays) followed by ``done``, the ``astreaming`` pieces of ``PleiadesProvider`` carry the same text and the
same reasoning, in order, and end with one final piece holding the ``finish_reason`` and the real token usage.
``acompletion`` returns the same text, reasoning, finish reason and usage as one response.

The chain under test is the real ``JobBroker`` (dispatcher, event routing, deduplication by ``seq``) and the
provider; the queue and the worker hub are in-memory fakes that play the worker.

"""

from __future__ import annotations

import asyncio
from typing import Any, Optional

import pytest
from hypothesis import given, settings, strategies as st

pytest.importorskip("litellm", reason="gateway package not installed in this environment")

from litellm.types.utils import ModelResponse  # noqa: E402

from server.provider.broker import JobBroker, set_active_broker  # noqa: E402
from server.provider.provider import PleiadesProvider  # noqa: E402
from server.scheduler.queue import Job, JobStatus, PreemptionSnapshot
from server.workers import protocol as proto
from server.workers.protocol import JobEvent

_TEXT = st.text(max_size=12)
_CHUNK = st.tuples(_TEXT, _TEXT, st.booleans())  # delta, reasoning delta, replay the same seq once more
_FINISH = st.sampled_from(["stop", "length", "tool_calls"])
_TOKENS = st.integers(min_value=0, max_value=100_000)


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

    async def own_worker_available(self, email: str, model: str) -> bool:
        return True

    async def own_worker_paused(self, email: str, model: str) -> bool:
        return False

    async def mark_running(self, job_id: str, worker_id: str) -> bool:
        return True

    async def renew_lease(self, job_id: str, worker_id: str) -> bool:
        return True

    async def fail(self, job_id, worker_id, error_code, retryable=False):
        return "failed"

    async def complete(self, job_id, worker_id, finish_reason, usage) -> bool:
        return True

    async def cancel(self, job_id: str) -> Optional[str]:
        return None

    async def status(self, job_id: str) -> Optional[JobStatus]:
        return JobStatus("running", "w1", None)

    async def preemption_snapshot(self, capacities) -> PreemptionSnapshot:
        return PreemptionSnapshot((), (), ())

    async def preempt(self, job_id: str, worker_id: str) -> bool:
        return False

    async def save_checkpoint(self, job_id, seq, text_, reasoning) -> None:
        return None

    async def load_checkpoint(self, job_id):
        return None

    async def purge_checkpoints(self, job_id: str) -> None:
        return None


class _Worker:
    """The hub fake: on ``assign`` it plays the worker and sends the scripted events to the broker."""

    def __init__(self, chunks, finish, prompt_tokens, completion_tokens) -> None:
        self.chunks, self.finish = chunks, finish
        self.usage = {"prompt_tokens": prompt_tokens, "completion_tokens": completion_tokens}
        self.listener = None
        self.tasks: list[asyncio.Task] = []

    def add_job_listener(self, listener) -> None:
        self.listener = listener

    def connected(self) -> list[str]:
        return ["w1"]

    def capacity(self, worker_id: str) -> int:
        return 4

    async def send(self, worker_id: str, message: dict[str, Any]) -> bool:
        if message["type"] == proto.ASSIGN:
            self.tasks.append(asyncio.ensure_future(self._play(message["job_id"])))
        return True

    async def _play(self, job_id: str) -> None:
        for seq, (delta, reasoning, replay) in enumerate(self.chunks):
            event = JobEvent(proto.CHUNK, "w1", job_id, {"seq": seq, "delta": delta, "reasoning_delta": reasoning})
            await self.listener(event)
            if replay:
                await self.listener(event)
            await asyncio.sleep(0)
        done = {"finish_reason": self.finish, "usage": dict(self.usage)}
        await self.listener(JobEvent(proto.DONE, "w1", job_id, done))


async def _run(chunks, finish, prompt_tokens, completion_tokens):
    """Return what ``astreaming`` and ``acompletion`` produced for the same scripted worker output."""
    results = []
    for stream in (True, False):
        worker = _Worker(chunks, finish, prompt_tokens, completion_tokens)
        broker = JobBroker(_Queue(), worker, job_timeout=10, poll_interval=0.05, dispatch_interval=0.01)  # type: ignore[arg-type]
        set_active_broker(broker)
        runner = asyncio.ensure_future(broker.run())
        provider = PleiadesProvider()
        params: dict[str, Any] = {"optional_params": {}, "litellm_params": {"metadata": {"user_api_key_user_id": "u@x"}}}
        try:
            if stream:
                results.append([c async for c in provider.astreaming("m1", [{"role": "user", "content": "hi"}], **params)])
            else:
                response = await provider.acompletion(
                    "m1", [{"role": "user", "content": "hi"}], model_response=ModelResponse(), **params
                )
                results.append(response)
        finally:
            runner.cancel()
            await asyncio.gather(runner, *worker.tasks, return_exceptions=True)
            set_active_broker(None)
    return results


def _piece(chunk) -> tuple[str, str]:
    """Text and reasoning of one streamed piece (``GenericStreamingChunk`` dict or ``ModelResponseStream``)."""
    if isinstance(chunk, dict):
        return chunk["text"], ""
    delta = chunk.choices[0].delta
    return delta.content or "", getattr(delta, "reasoning_content", None) or ""


@settings(max_examples=100, deadline=None)
@given(st.lists(_CHUNK, max_size=8), _FINISH, _TOKENS, _TOKENS)
def test_streaming_and_completion_return_what_the_worker_generated(chunks, finish, prompt_tokens, completion_tokens):
    pieces, response = asyncio.run(_run(chunks, finish, prompt_tokens, completion_tokens))
    expected_text = "".join(c[0] for c in chunks)
    expected_reasoning = "".join(c[1] for c in chunks)

    *body, final = pieces
    assert len(body) == len(chunks)  # one piece per chunk, replays dropped
    for piece, (delta, reasoning, _) in zip(body, chunks):
        assert _piece(piece) == (delta, reasoning)
        assert (isinstance(piece, dict) and piece["is_finished"]) is False
    assert isinstance(final, dict) and final["is_finished"] is True
    assert final["text"] == "" and final["finish_reason"] == finish
    assert final["usage"] == {
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion_tokens,
        "total_tokens": prompt_tokens + completion_tokens,
    }

    message = response.choices[0].message
    assert message.content == expected_text
    assert (getattr(message, "reasoning_content", None) or "") == expected_reasoning
    assert response.choices[0].finish_reason == finish
    assert (response.usage.prompt_tokens, response.usage.completion_tokens) == (prompt_tokens, completion_tokens)
