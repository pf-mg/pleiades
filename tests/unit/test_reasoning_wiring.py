"""Reasoning reaches the provider: chunk aliases, allow-listed params, and bytes handed to the meter at close."""
from __future__ import annotations

import pytest

from server.provider.broker import Finished  # noqa: E402\nfrom server.quotas.meter import Ticket, UsageMeter, set_active_meter  # noqa: E402
from server.workers import protocol as proto  # noqa: E402


@pytest.mark.parametrize("field", ["reasoning_delta", "reasoning", "reasoning_content", "thinking"])
def test_chunk_accepts_every_reasoning_name(field):
    event = proto.parse_job_event({"type": proto.CHUNK, "job_id": "j1", "seq": 0, "delta": "a", field: "why"}, "w1")
    assert event.data["delta"] == "a"
    assert event.data["reasoning_delta"] == "why"


def test_chat_template_kwargs_is_passed_to_the_worker():
    pytest.importorskip("litellm", reason="gateway package not installed in this environment")
    from server.provider.provider import PASSED_PARAMS, build_payload

    assert "chat_template_kwargs" in PASSED_PARAMS
    params = {"chat_template_kwargs": {"enable_thinking": False}}
    assert build_payload([], params)["params"] == params


def test_close_receives_text_and_reasoning_bytes():
    pytest.importorskip("litellm", reason="gateway package not installed in this environment")
    from server.provider.provider import _weighted

    import asyncio

    seen = {}

    class Spy(UsageMeter):
        def __init__(self) -> None:
            pass

        async def close(self, ticket, email, worker_id, input_tokens, output_tokens, user_id=None, text_bytes=0, reasoning_bytes=0):
            seen.update(text_bytes=text_bytes, reasoning_bytes=reasoning_bytes)
            return 1.0

    set_active_meter(Spy())
    try:
        done = Finished("stop", 3, 0, "w1", 5, 7)
        asyncio.run(_weighted(Ticket("m", "m", 1.0), "", done, "u1"))
    finally:
        set_active_meter(None)
    assert seen == {"text_bytes": 5, "reasoning_bytes": 7}
