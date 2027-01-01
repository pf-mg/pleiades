"""Backend_Rule table and the hidden tuning commands of the Worker_CLI."""

from __future__ import annotations

import json

import pytest

from worker.cli import commands
from worker.cli import ollama_tuning as ot


def _run(capsys, *argv):
    code = commands.main(list(argv))
    return code, capsys.readouterr().out


def test_backend_rule_has_minimum_and_measured_version():
    rule = ot.BACKEND_RULE
    assert rule.min_compute_capability == (12, 0)
    assert rule.measured_ollama_version
    assert rule.backend == "cuda_v12"


def test_parse_compute_capability_examples():
    assert ot.parse_compute_capability("12.0") == (12, 0)
    assert ot.parse_compute_capability(" 8.9\n") == (8, 9)
    assert ot.parse_compute_capability("12") is None
    assert ot.parse_compute_capability("") is None


def test_plan_blackwell_with_cuda_v12(capsys):
    code, out = _run(capsys, "tuning-plan", "--capabilities", "12.0", "--cuda-v12", "yes", "--gpus", "1", "--json")
    data = json.loads(out)
    assert code == 0 and data["prefer_cuda_v12"] is True
    assert data["write"] == {
        "OLLAMA_LLM_LIBRARY": "cuda_v12",
        "CUDA_CACHE_MAXSIZE": "4294967296",
        "OLLAMA_MAX_LOADED_MODELS": "1",
        "OLLAMA_KEEP_ALIVE": "-1",
    }
    assert data["kept"] == {}
    assert data["backend_rule"]["measured_ollama_version"] == ot.BACKEND_RULE.measured_ollama_version


def test_plan_older_gpu_gets_only_residency_variables(capsys):
    _, out = _run(capsys, "tuning-plan", "--capabilities", "8.9", "--cuda-v12", "yes", "--gpus", "1", "--json")
    data = json.loads(out)
    assert data["prefer_cuda_v12"] is False
    assert data["write"] == {"OLLAMA_MAX_LOADED_MODELS": "1", "OLLAMA_KEEP_ALIVE": "-1"}


def test_plan_keeps_existing_values_and_never_sets_two_loaded_models(capsys):
    _, out = _run(
        capsys, "tuning-plan", "--capabilities", "12.0", "9.0", "--cuda-v12", "yes", "--gpus", "2",
        "--existing", "OLLAMA_MAX_LOADED_MODELS=2", "OLLAMA_KEEP_ALIVE=", "--json",
    )
    data = json.loads(out)
    assert data["kept"] == {"OLLAMA_MAX_LOADED_MODELS": "2"}
    assert data["write"]["OLLAMA_KEEP_ALIVE"] == "-1"
    assert "OLLAMA_MAX_LOADED_MODELS" not in data["write"]


def test_plan_without_nvidia_gpu_writes_nothing(capsys):
    _, out = _run(capsys, "tuning-plan", "--cuda-v12", "no", "--gpus", "0", "--json")
    assert json.loads(out)["write"] == {}


def test_probe_verdict_command(capsys):
    assert json.loads(_run(capsys, "tuning-probe-verdict", "--seconds", "16.2")[1])["verdict"] == "within"
    assert json.loads(_run(capsys, "tuning-probe-verdict", "--seconds", "122.7")[1])["verdict"] == "above"


def test_record_command_add_show_remove_delete(tmp_path, capsys):
    path = str(tmp_path / "tuning.json")
    _run(capsys, "tuning-record", "add", "OLLAMA_KEEP_ALIVE", "-1", "--path", path)
    _run(capsys, "tuning-record", "add", "OLLAMA_LLM_LIBRARY", "cuda_v12", "--path", path)
    shown = json.loads(_run(capsys, "tuning-record", "show", "--path", path)[1])
    assert shown["variables"] == {"OLLAMA_KEEP_ALIVE": "-1", "OLLAMA_LLM_LIBRARY": "cuda_v12"}
    _, out = _run(capsys, "tuning-record", "remove-matching", "--path", path, "--current",
                  "OLLAMA_KEEP_ALIVE=-1", "OLLAMA_LLM_LIBRARY=cuda_v13")
    result = json.loads(out)
    assert result["removed"] == {"OLLAMA_KEEP_ALIVE": "-1"}
    assert result["changed"] == {"OLLAMA_LLM_LIBRARY": "cuda_v12"}
    _run(capsys, "tuning-record", "delete", "--path", path)
    assert not (tmp_path / "tuning.json").exists()


def test_record_command_keeps_the_defender_exclusion_apart_from_the_variables(tmp_path, capsys):
    path = str(tmp_path / "tuning.json")
    folder = r"C:\Users\x\AppData\Local\Programs\Ollama"
    _run(capsys, "tuning-record", "add", "OLLAMA_KEEP_ALIVE", "-1", "--path", path)
    shown = json.loads(_run(capsys, "tuning-record", "set-defender", folder, "--path", path)[1])
    assert shown == {"variables": {"OLLAMA_KEEP_ALIVE": "-1"}, "defender_exclusion": folder}
    # Removing the matching variables leaves the exclusion in the record.
    _run(capsys, "tuning-record", "remove-matching", "--path", path, "--current", "OLLAMA_KEEP_ALIVE=-1")
    assert json.loads(_run(capsys, "tuning-record", "show", "--path", path)[1]) == {
        "variables": {}, "defender_exclusion": folder}
    shown = json.loads(_run(capsys, "tuning-record", "clear-defender", "--path", path)[1])
    assert shown == {"variables": {}}


def test_hidden_commands_stay_out_of_help(capsys):
    with pytest.raises(SystemExit):
        commands.main(["--help"])
    out = capsys.readouterr().out
    assert "tuning-" not in out and "status" in out


def test_change_set_is_opt_in():
    env = {"OLLAMA_KEEP_ALIVE": "5m"}
    record = ot.apply_change_set(env, {"OLLAMA_KEEP_ALIVE": "-1"}, opt_in=False)
    assert env == {"OLLAMA_KEEP_ALIVE": "5m"} and record == ot.TuningRecord()


def test_change_set_records_previous_values_and_reverts():
    env = {"OLLAMA_KEEP_ALIVE": "5m", "PATH": "x"}
    changes = {"OLLAMA_KEEP_ALIVE": "-1", "OLLAMA_MAX_LOADED_MODELS": "1", "PATH": "evil"}
    record = ot.apply_change_set(env, changes, opt_in=True)
    assert env["OLLAMA_MAX_LOADED_MODELS"] == "1" and env["PATH"] == "x"
    assert record.previous == {"OLLAMA_KEEP_ALIVE": "5m"}
    remaining = ot.revert_change_set(env, record)
    assert env == {"OLLAMA_KEEP_ALIVE": "5m", "PATH": "x"} and remaining.variables == {}


def test_revert_leaves_a_value_the_owner_changed(tmp_path):
    env: dict[str, str] = {}
    record = ot.apply_change_set(env, {"OLLAMA_KEEP_ALIVE": "-1"}, opt_in=True)
    env["OLLAMA_KEEP_ALIVE"] = "10m"
    path = tmp_path / "tuning.json"
    ot.write_record(path, record)
    remaining = ot.revert_change_set(env, ot.read_record(path))
    assert env == {"OLLAMA_KEEP_ALIVE": "10m"} and remaining.variables == {"OLLAMA_KEEP_ALIVE": "-1"}
