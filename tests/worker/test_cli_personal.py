"""Worker CLI of a personal worker: registration with the use scope, the personal code, the use scope and allocation."""
import json

import httpx
import pytest
from cli import commands, state

TOKEN = "pld_wk_" + "x" * 20
OWNER = "owner-user"


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("PLEIADES_WORKER_HOME", str(tmp_path / "state"))
    monkeypatch.delenv("PLEIADES_API_KEY", raising=False)
    monkeypatch.delenv("PLEIADES_CLIENT_URL", raising=False)
    return tmp_path / "state"


def serve(monkeypatch, handler):
    monkeypatch.setattr(commands, "_http", lambda url, timeout=20: httpx.Client(transport=httpx.MockTransport(handler)))


def register_reply(request: httpx.Request) -> httpx.Response:
    body = json.loads(request.content)
    return httpx.Response(
        201,
        json={
            "worker_id": "w1",
            "name": body["name"],
            "token": TOKEN,
            "sharing": body.get("sharing", "private"),
            "owner_email": OWNER,
        },
    )


def test_register_sends_the_use_scope_and_keeps_the_owner(monkeypatch, capsys):
    seen = {}

    def handler(request):
        seen.update(json.loads(request.content))
        return register_reply(request)

    serve(monkeypatch, handler)
    assert commands.main(["register", "--server", "http://s:4001", "--code", "pld_rc_a", "--name", "box", "--use-scope", "cluster"]) == 0
    assert seen["sharing"] == "shared"
    config = state.load_config()
    assert (config["owner_email"], config["sharing"]) == (OWNER, "shared")
    assert f"Personal worker of {OWNER}, use scope: whole cluster" in capsys.readouterr().out
    assert commands.main(["status"]) == 0
    assert f"Owner:     {OWNER} (use scope: whole cluster" in capsys.readouterr().out


def test_register_without_a_use_scope_sends_none(monkeypatch):
    seen = {}

    def handler(request):
        seen.update(json.loads(request.content))
        return register_reply(request)

    serve(monkeypatch, handler)
    assert commands.main(["register", "--server", "http://s:4001", "--code", "pld_rc_a"]) == 0
    assert "sharing" not in seen


def test_personal_registration_asks_the_client_port_for_the_code(monkeypatch):
    calls = []

    def handler(request):
        calls.append((request.method, request.url.host, request.url.path, request.headers.get("authorization")))
        if request.url.path == "/v1/pleiades/workers/registration-code":
            return httpx.Response(201, json={"code": "pld_rc_personal", "owner_email": OWNER})
        assert json.loads(request.content)["code"] == "pld_rc_personal"
        return register_reply(request)

    serve(monkeypatch, handler)
    monkeypatch.setenv("PLEIADES_API_KEY", "sk-test-key")
    assert commands.main(["register", "--personal", "--client-url", "http://s:4000", "--server", "http://s:4001"]) == 0
    assert calls[0] == ("POST", "s", "/v1/pleiades/workers/registration-code", "Bearer sk-test-key")
    assert state.load_token() == TOKEN


def test_personal_registration_needs_the_key_and_reports_a_refusal(monkeypatch, capsys):
    serve(monkeypatch, lambda request: httpx.Response(401, json={"error": "invalid_token", "message": "Bad key."}))
    assert commands.main(["register", "--personal", "--client-url", "http://s:4000", "--server", "http://s:4001"]) == 1
    assert "PLEIADES_API_KEY" in capsys.readouterr().err
    monkeypatch.setenv("PLEIADES_API_KEY", "sk-test-key")
    assert commands.main(["register", "--personal", "--client-url", "http://s:4000", "--server", "http://s:4001"]) == 1
    assert "401: Bad key." in capsys.readouterr().err
    assert state.load_token() is None


def registered(monkeypatch, handler):
    serve(monkeypatch, handler)
    state.save_token(TOKEN)
    state.save_config({"server_url": "http://s:4001", "worker_id": "w1", "name": "box", "paused": False})


def test_use_scope_command_changes_the_scope(monkeypatch, capsys):
    seen = []

    def handler(request):
        seen.append((request.url.path, request.headers["authorization"], json.loads(request.content)))
        return httpx.Response(200, json={"worker_id": "w1", "sharing": "shared"})

    registered(monkeypatch, handler)
    assert commands.main(["use-scope", "cluster"]) == 0
    assert seen == [("/pleiades/worker/sharing", f"Bearer {TOKEN}", {"sharing": "shared"})]
    assert state.load_config()["sharing"] == "shared"
    assert "cluster" in capsys.readouterr().out


def test_use_scope_refused_for_a_worker_without_an_owner(monkeypatch, capsys):
    registered(
        monkeypatch,
        lambda request: httpx.Response(403, json={"detail": {"code": "forbidden", "message": "Only the owner can do this."}}),
    )
    assert commands.main(["use-scope", "owner"]) == 1
    assert "403: Only the owner can do this." in capsys.readouterr().err
    assert "sharing" not in state.load_config()


def test_allocation_show_and_accept(monkeypatch, capsys):
    def handler(request):
        if request.method == "GET":
            return httpx.Response(200, json={"active": ["a"], "pending": [{"model": "b", "requested_by": "admin"}]})
        return httpx.Response(200, json={"accepted": ["b"]})

    registered(monkeypatch, handler)
    assert commands.main(["allocation"]) == 0
    out = capsys.readouterr().out
    assert "Active:  a" in out and "b (asked by admin)" in out and "allocation accept" in out
    assert commands.main(["allocation", "accept"]) == 0
    assert "Accepted: b" in capsys.readouterr().out


def test_personal_commands_need_a_registration(capsys):
    assert commands.main(["use-scope", "owner"]) == 1
    assert commands.main(["allocation", "accept"]) == 1
    assert "not registered" in capsys.readouterr().err
