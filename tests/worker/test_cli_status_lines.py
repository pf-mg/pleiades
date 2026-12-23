"""Status lines of the Ollama tuning: "CUDA backend" and "Ollama in use by the Owner"."""
import pytest

from cli import commands, ollama_tuning, state

TOKEN = "pld_wk_" + "x" * 20


@pytest.fixture(autouse=True)
def home(tmp_path, monkeypatch):
    monkeypatch.setenv("PLEIADES_WORKER_HOME", str(tmp_path / "state"))
    state.save_token(TOKEN)
    state.save_config({"name": "box", "worker_id": "w1", "server_url": "http://s"})
    return tmp_path / "state"


def _status(monkeypatch, capsys, backend="", **fields):
    monkeypatch.setattr(commands, "_user_env", lambda name: backend)
    if fields is not None:
        state.write_status(connected=True, active_jobs=0, capacity=0, models=["chat"], **fields)
    assert commands.main(["status"]) == 0
    return capsys.readouterr().out


def test_backend_default_without_record(monkeypatch, capsys):
    assert "CUDA backend: default" in _status(monkeypatch, capsys)


def test_backend_set_by_installer_when_record_matches(monkeypatch, capsys):
    ollama_tuning.write_record(ollama_tuning.record_path(), ollama_tuning.TuningRecord({"OLLAMA_LLM_LIBRARY": "cuda_v12"}))
    assert "CUDA backend: cuda_v12 (set by the installer)" in _status(monkeypatch, capsys, backend="cuda_v12")


def test_backend_set_by_owner_when_value_differs_from_record(monkeypatch, capsys):
    ollama_tuning.write_record(ollama_tuning.record_path(), ollama_tuning.TuningRecord({"OLLAMA_KEEP_ALIVE": "-1"}))
    assert "CUDA backend: cuda_v13 (set by the Owner)" in _status(monkeypatch, capsys, backend="cuda_v13")


def test_backend_value_without_record_names_no_origin(monkeypatch, capsys):
    out = _status(monkeypatch, capsys, backend="cuda_v12")
    assert "CUDA backend: cuda_v12\n" in out


def test_owner_use_line_printed(monkeypatch, capsys):
    out = _status(monkeypatch, capsys, owner_use={"models": ["embed", "other"], "idle_remaining_seconds": 540.4})
    assert "Ollama in use by the Owner: embed, other, 540 s until Pleiades takes the GPU back" in out


@pytest.mark.parametrize(
    "entry",
    [None, {}, {"models": ["embed"]}, {"idle_remaining_seconds": 5}, {"models": [], "idle_remaining_seconds": 5}, "x", {"models": "embed", "idle_remaining_seconds": 5}],
)
def test_owner_use_line_omitted_when_missing_or_malformed(monkeypatch, capsys, entry):
    fields = {} if entry is None else {"owner_use": entry}
    assert "in use by the Owner" not in _status(monkeypatch, capsys, **fields)


def test_owner_use_line_not_shown_when_worker_not_running(monkeypatch, capsys):
    monkeypatch.setattr(commands, "_user_env", lambda name: "")
    assert commands.main(["status"]) == 0
    out = capsys.readouterr().out
    assert "not running" in out and "in use by the Owner" not in out and "CUDA backend: default" in out
