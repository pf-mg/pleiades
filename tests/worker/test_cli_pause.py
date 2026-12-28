"""``pause --for``, ``resume`` and ``status`` of the Worker_CLI, and the pause handling of the Worker_Agent (Requirement 24)."""
import asyncio
import json
from datetime import datetime, timedelta, timezone

import httpx
import pytest

from cli import commands, state
from cli.agent import Agent, RuntimeSettings
from cli.pause import PauseRecord

TOKEN = "pld_wk_" + "x" * 20
FIVE = "30m, 1h, 2h, 4h, 8h"


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("PLEIADES_WORKER_HOME", str(tmp_path / "state"))
    state.save_token(TOKEN)
    state.save_config({"server_url": "http://s:4001", "worker_id": "w1", "name": "box"})
    return tmp_path / "state"


class Gateway:
    """A Gateway on the worker port that answers the pause routes. Its clock is ``skew`` seconds ahead of this machine."""

    def __init__(self, skew: float = 0.0) -> None:
        self.skew = skew
        self.requests: list[tuple[str, dict]] = []
        self.pause_answer: httpx.Response | None = None
        self.resume_answer: httpx.Response | None = None

    def handler(self, request: httpx.Request) -> httpx.Response:
        assert request.headers["authorization"] == f"Bearer {TOKEN}"
        body = json.loads(request.content) if request.content else {}
        self.requests.append((request.url.path, body))
        if request.url.path.endswith("/pause"):
            if self.pause_answer is not None:
                return self.pause_answer
            server_time = datetime.now(timezone.utc) + timedelta(seconds=self.skew)
            until = server_time + timedelta(seconds=body["duration_seconds"])
            return httpx.Response(200, json={"paused_until": until.isoformat(), "duration_seconds": body["duration_seconds"], "server_time": server_time.isoformat()})
        return self.resume_answer or httpx.Response(200, json={"ended": True})

    def install(self, monkeypatch) -> "Gateway":
        monkeypatch.setattr(commands, "_http", lambda url, timeout=20: httpx.Client(transport=httpx.MockTransport(self.handler)))
        return self


def error(code: str, status: int, **details) -> httpx.Response:
    return httpx.Response(status, json={"error": code, "message": "x", "details": details})


# --- pause --for -----------------------------------------------------------------------------------------------


@pytest.mark.parametrize("argv", [["pause"], ["pause", "--for", "45m"], ["pause", "--for", "9h"], ["pause", "--for", "0"], ["pause", "--for", "1d"], ["pause", "--for", "90"], ["pause", "--for", "1H"], ["pause", "--for", ""]])
def test_a_missing_or_invalid_duration_prints_the_five_values_exits_with_status_2_and_sends_nothing(argv, monkeypatch, capsys):
    gateway = Gateway().install(monkeypatch)
    assert commands.main(argv) == 2
    assert FIVE in capsys.readouterr().err
    assert gateway.requests == [] and state.load_pause() is None and "pause" not in state.load_config()


@pytest.mark.parametrize(("token", "seconds"), [("30m", 1800), ("1h", 3600), ("2h", 7200), ("4h", 14400), ("8h", 28800)])
def test_a_valid_duration_is_sent_in_seconds_and_the_gateway_deadline_is_stored(token, seconds, monkeypatch, capsys):
    gateway = Gateway().install(monkeypatch)
    assert commands.main(["pause", "--for", token]) == 0
    assert gateway.requests == [("/pleiades/worker/pause", {"duration_seconds": seconds})]  # no time of this machine is sent
    record = state.load_pause()
    assert record.duration_seconds == seconds and record.until > datetime.now(timezone.utc)
    assert "Paused until" in capsys.readouterr().out


def test_the_stored_offset_is_the_difference_between_the_gateway_clock_and_this_one(monkeypatch):
    Gateway(skew=3600).install(monkeypatch)
    commands.main(["pause", "--for", "30m"])
    assert 3590 < state.load_pause().clock_offset_seconds < 3610


def test_an_unreachable_gateway_refuses_the_pause_names_the_cause_and_stores_nothing(monkeypatch, capsys):
    def down(url, timeout=20):
        def refuse(request):
            raise httpx.ConnectError("no route")

        return httpx.Client(transport=httpx.MockTransport(refuse))

    monkeypatch.setattr(commands, "_http", down)
    assert commands.main(["pause", "--for", "1h"]) == 1
    assert "ConnectError" in capsys.readouterr().err
    assert state.load_pause() is None


def test_a_second_pause_names_the_remaining_time_and_tells_to_resume_first(monkeypatch, capsys):
    gateway = Gateway().install(monkeypatch)
    gateway.pause_answer = error("already_paused", 409, remaining_seconds=5400)
    assert commands.main(["pause", "--for", "1h"]) == 1
    err = capsys.readouterr().err
    assert "already paused" in err and "1 h 30 min" in err and "resume" in err
    assert state.load_pause() is None


def test_an_answer_without_a_valid_deadline_stores_nothing(monkeypatch, capsys):
    gateway = Gateway().install(monkeypatch)
    gateway.pause_answer = httpx.Response(200, json={"paused_until": "tomorrow"})
    assert commands.main(["pause", "--for", "1h"]) == 1 and state.load_pause() is None


def test_a_machine_that_is_not_registered_cannot_pause(monkeypatch, home):
    Gateway().install(monkeypatch)
    (home / state.TOKEN_FILE).unlink()
    assert commands.main(["pause", "--for", "1h"]) == 1


# --- resume ----------------------------------------------------------------------------------------------------


def test_resume_goes_through_the_gateway_and_removes_the_local_record(monkeypatch, capsys):
    gateway = Gateway().install(monkeypatch)
    commands.main(["pause", "--for", "2h"])
    assert commands.main(["resume"]) == 0
    assert gateway.requests[-1][0] == "/pleiades/worker/resume" and state.load_pause() is None
    assert "Resumed" in capsys.readouterr().out


def test_resume_during_an_admin_pause_says_so_and_keeps_the_record(monkeypatch, capsys):
    gateway = Gateway().install(monkeypatch)
    commands.main(["pause", "--for", "2h"])
    gateway.resume_answer = error("pause_set_by_admin", 409)
    assert commands.main(["resume"]) == 1
    assert "administrator" in capsys.readouterr().err and state.load_pause() is not None


def test_resume_with_the_gateway_down_changes_nothing(monkeypatch):
    Gateway().install(monkeypatch)
    commands.main(["pause", "--for", "2h"])
    monkeypatch.setattr(commands, "_http", lambda url, timeout=20: httpx.Client(transport=httpx.MockTransport(lambda r: (_ for _ in ()).throw(httpx.ConnectError("x")))))
    assert commands.main(["resume"]) == 1 and state.load_pause() is not None


# --- status ----------------------------------------------------------------------------------------------------


def test_status_shows_the_end_time_and_the_remaining_time_marked_last_known_when_not_connected(monkeypatch, capsys):
    Gateway().install(monkeypatch)
    commands.main(["pause", "--for", "1h"])
    capsys.readouterr()
    assert commands.main(["status"]) == 0
    line = next(l for l in capsys.readouterr().out.splitlines() if l.startswith("Paused:"))
    assert "until" in line and "left" in line and "last known" in line


def test_status_does_not_mark_the_pause_last_known_while_connected(monkeypatch, capsys):
    Gateway().install(monkeypatch)
    commands.main(["pause", "--for", "1h"])
    state.write_status(connected=True, active_jobs=0, capacity=1, models=[])
    capsys.readouterr()
    commands.main(["status"])
    line = next(l for l in capsys.readouterr().out.splitlines() if l.startswith("Paused:"))
    assert "last known" not in line


def test_status_shows_no_pause_line_once_the_deadline_has_passed(capsys):
    state.store_pause(PauseRecord(datetime.now(timezone.utc) - timedelta(minutes=1), 1800, 0.0))
    commands.main(["status"])
    assert "Paused:" not in capsys.readouterr().out


# --- the agent -------------------------------------------------------------------------------------------------


class FakeWs:
    def __init__(self) -> None:
        self.sent: list[dict] = []

    async def send(self, raw):
        self.sent.append(json.loads(raw))


def make_agent() -> Agent:
    agent = Agent("https://s:4001", TOKEN, "box", RuntimeSettings(ollama_url="http://127.0.0.1:9", runtime="ollama"))
    agent.policy = {"m": {"model": "m", "state": "available"}}
    agent._announced = {"m": "ollama"}
    return agent


def ready_message(agent: Agent) -> dict:
    async def scenario():
        ws = FakeWs()
        task = asyncio.create_task(agent._control(ws))
        await asyncio.sleep(0.05)
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)
        return ws.sent[-1]

    return asyncio.run(scenario())


def pause_state(**fields) -> dict:
    server_time = datetime.now(timezone.utc)
    base = {"type": "pause_state", "server_time": server_time.isoformat()}
    if fields.get("paused"):
        base.update(duration_seconds=3600, paused_until=(server_time + timedelta(hours=1)).isoformat(), paused_by="owner")
    return {**base, **fields}


def test_a_stored_pause_survives_a_restart_of_the_agent():
    state.store_pause(PauseRecord(datetime.now(timezone.utc) + timedelta(minutes=40), 3600, 0.0))
    assert state.discard_invalid_pause() is False
    assert make_agent()._pause_active() is True


def test_a_pause_that_has_passed_its_deadline_ends_by_itself():
    state.store_pause(PauseRecord(datetime.now(timezone.utc) - timedelta(seconds=1), 3600, 0.0))
    assert make_agent()._pause_active() is False


def test_the_estimate_uses_the_stored_offset_so_a_wrong_local_clock_changes_nothing():
    gateway_now = datetime.now(timezone.utc) + timedelta(hours=5)  # this machine is 5 hours behind the Gateway
    state.store_pause(PauseRecord(gateway_now + timedelta(minutes=10), 1800, 5 * 3600.0))
    assert make_agent()._pause_active() is True


def test_a_paused_agent_reports_capacity_zero_and_paused_in_ready():
    state.store_pause(PauseRecord(datetime.now(timezone.utc) + timedelta(hours=1), 3600, 0.0))
    assert ready_message(make_agent()) == {"type": "ready", "capacity": 0, "paused": True}


def test_a_pause_state_that_says_paused_is_stored_and_one_that_says_ended_removes_it():
    agent = make_agent()
    agent._apply_pause_state(pause_state(paused=True))
    assert agent._pause_active() is True and state.load_pause().duration_seconds == 3600
    agent._apply_pause_state(pause_state(paused=False))
    assert agent._pause_active() is False and state.load_pause() is None


def test_the_gateway_wins_in_both_directions_after_a_reconnection():
    agent = make_agent()
    state.store_pause(PauseRecord(datetime.now(timezone.utc) + timedelta(hours=1), 3600, 0.0))
    agent._apply_pause_state(pause_state(paused=False))  # the Gateway has no pause: resume
    assert state.load_pause() is None
    agent._apply_pause_state(pause_state(paused=True))  # the Gateway has one the local file does not hold: pause
    assert state.load_pause() is not None


def test_a_pause_state_without_a_valid_deadline_changes_nothing():
    agent = make_agent()
    agent._apply_pause_state({"type": "pause_state", "paused": True, "paused_until": "soon", "server_time": "now"})
    assert state.load_pause() is None


def test_a_job_assigned_during_a_pause_is_refused_with_a_retryable_worker_paused():
    state.store_pause(PauseRecord(datetime.now(timezone.utc) + timedelta(hours=1), 3600, 0.0))
    agent, ws = make_agent(), FakeWs()
    asyncio.run(agent._assign(ws, {"type": "assign", "job_id": "j1", "model": "m", "messages": []}))
    assert ws.sent == [{"type": "error", "job_id": "j1", "code": "worker_paused", "message": "The worker is paused.", "retryable": True}]
    assert agent._jobs == {}


def test_an_earlier_unlimited_paused_flag_is_discarded_at_start_without_a_conversion_or_a_request(monkeypatch):
    state.update_config(paused=True)
    contacted = []
    monkeypatch.setattr(commands, "_http", lambda *a, **k: contacted.append(a))
    assert state.discard_invalid_pause() is True
    assert "paused" not in state.load_config() and state.load_pause() is None and contacted == []
    assert make_agent()._pause_active() is False


@pytest.mark.parametrize("record", [{"until": "tomorrow", "duration_seconds": 3600, "clock_offset_seconds": 0}, {"duration_seconds": 3600}, "text", 5, {"until": "2030-01-01T00:00:00+00:00", "duration_seconds": 5400, "clock_offset_seconds": 0}])
def test_a_local_record_without_a_valid_deadline_is_discarded_at_start(record):
    state.update_config(pause=record)
    assert state.discard_invalid_pause() is True
    assert "pause" not in state.load_config()


def test_a_valid_record_next_to_an_old_flag_is_kept_and_only_the_flag_goes():
    state.store_pause(PauseRecord(datetime.now(timezone.utc) + timedelta(hours=1), 3600, 0.0))
    state.update_config(paused=True)
    assert state.discard_invalid_pause() is True
    assert state.load_pause() is not None and "paused" not in state.load_config()
