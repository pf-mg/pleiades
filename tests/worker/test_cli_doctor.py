"""``status --json`` and ``doctor`` (Requirements 11.3, 11.4, 11.5)."""
import json

import pytest

from cli import commands, doctor, state

TOKEN = "pld_wk_" + "a1B2" * 8
CODE = "pld_rc_" + "Z9y8" * 6


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("PLEIADES_WORKER_HOME", str(tmp_path / "state"))
    monkeypatch.setattr(commands, "query_local_api", lambda op, timeout=3.0: None)
    state.save_token(TOKEN)
    state.save_config({"name": "box", "worker_id": "w1", "server_url": "https://gw.example.test:4001"})
    return tmp_path / "state"


def test_redact_removes_secrets_and_remote_hosts():
    text = f"token {TOKEN} code={CODE} Authorization: Bearer abcdef123456 at https://gw.example.test:4001/x and http://127.0.0.1:11434"
    out = doctor.redact(text, hosts=["gw.example.test"])
    for secret in (TOKEN, CODE, "abcdef123456", "gw.example.test"):
        assert secret not in out
    assert "127.0.0.1:11434" in out


def test_redact_hides_user_name_in_paths():
    out = doctor.redact(r"C:\Users\someone\AppData\x and /home/someone/.pleiades")
    assert "someone" not in out


def test_status_json_uses_status_file(capsys):
    state.write_status(connected=True, active_jobs=1, capacity=2, models=["chat"], last_error=f"bad {TOKEN}")
    assert commands.main(["status", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["source"] == "status_file" and data["status"]["active_jobs"] == 1
    assert TOKEN not in json.dumps(data)


def test_status_json_prefers_local_api(monkeypatch, capsys):
    monkeypatch.setattr(commands, "query_local_api", lambda op, timeout=3.0: {"connected": True, "paused": False})
    assert commands.main(["status", "--json"]) == 0
    data = json.loads(capsys.readouterr().out)
    assert data["source"] == "local_api" and data["status"]["connected"] is True


def test_status_json_not_registered(home, capsys):
    state.clear_registration()
    assert commands.main(["status", "--json"]) == 1
    assert json.loads(capsys.readouterr().out) == {"registered": False}


def test_doctor_report_is_redacted(monkeypatch, capsys):
    monkeypatch.setattr(doctor, "check_gpu", lambda: [doctor.Check("GPU", doctor.WARN, f"none {TOKEN}")])
    monkeypatch.setattr(doctor, "check_runtimes", lambda urls, get=None: [doctor.Check("Runtime ollama", doctor.OK, "HTTP 200")])
    monkeypatch.setattr(
        doctor, "check_gateway", lambda url, get=None: [doctor.Check("Gateway reachable", doctor.FAIL, "failed to reach gw.example.test")]
    )
    assert commands.main(["doctor"]) == 1
    out = capsys.readouterr().out
    assert "Gateway reachable" in out and "Install mode" in out
    assert TOKEN not in out and "gw.example.test" not in out
