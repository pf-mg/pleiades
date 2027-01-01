"""Token rotation: the Worker stores the new token privately and uses it on the next connection."""
import asyncio
import json
import logging
import os

import pytest

from cli import state
from cli.agent import Agent, RuntimeSettings

OLD = "pld_wk_" + "o" * 20
NEW = "pld_wk_" + "n" * 20


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("PLEIADES_WORKER_HOME", str(tmp_path / "state"))
    state.save_token(OLD)


class OneMessageWs:
    def __init__(self, *messages):
        self._messages = [json.dumps(m) for m in messages]

    def __aiter__(self):
        return self._iter()

    async def _iter(self):
        for raw in self._messages:
            yield raw


def _rotate(agent, message):
    asyncio.run(agent._receive_loop(OneMessageWs(message)))


def test_token_rotate_stores_the_next_token_and_keeps_the_current(caplog):
    agent = Agent("https://s:4001", OLD, "box", RuntimeSettings())
    with caplog.at_level(logging.DEBUG):
        _rotate(agent, {"type": "token_rotate", "token": NEW, "overlap_ends_at": "2030-01-01T00:00:00+00:00"})
    assert state.load_next_token() == NEW
    assert state.load_token() == OLD
    assert NEW not in caplog.text
    if os.name != "nt":
        assert (state.state_dir() / state.NEXT_TOKEN_FILE).stat().st_mode & 0o777 == 0o600


@pytest.mark.parametrize("token", [None, 5, "", "plain", OLD])
def test_token_rotate_ignores_an_invalid_token(token):
    agent = Agent("https://s:4001", OLD, "box", RuntimeSettings())
    _rotate(agent, {"type": "token_rotate", "token": token, "overlap_ends_at": "x"})
    assert state.load_next_token() is None


def test_promote_replaces_the_current_token_and_removes_the_next_file():
    state.save_next_token(NEW)
    assert state.promote_next_token() == NEW
    assert state.load_token() == NEW
    assert state.load_next_token() is None
    assert state.promote_next_token() is None


def test_clear_registration_removes_the_next_token():
    state.save_next_token(NEW)
    state.clear_registration()
    assert state.load_next_token() is None
