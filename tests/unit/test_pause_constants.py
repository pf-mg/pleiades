"""The worker bundle does not import ``server/``, so the pause constants exist twice. They must stay equal."""
from __future__ import annotations

from server.workers import pause as gateway
from worker.cli import pause as agent


def test_the_duration_constants_of_the_gateway_and_the_worker_are_equal():
    assert gateway.ALLOWED_PAUSE_SECONDS == agent.ALLOWED_PAUSE_SECONDS
    assert gateway.MAX_PAUSE_SECONDS == agent.MAX_PAUSE_SECONDS == max(agent.ALLOWED_PAUSE_SECONDS)


def test_every_allowed_duration_has_a_token_and_the_tokens_cover_nothing_else():
    assert tuple(agent.format_duration_token(s) for s in gateway.ALLOWED_PAUSE_SECONDS) == agent.DURATION_TOKENS
    assert tuple(agent.parse_duration_token(t) for t in agent.DURATION_TOKENS) == gateway.ALLOWED_PAUSE_SECONDS
