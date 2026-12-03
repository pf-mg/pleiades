"""Worker configuration: env fallbacks, runtime validation, config file migration.

Covers Requirements 2.8, 5.1, 5.2, 5.8, 9.5 (Properties 3 and 10).
"""
import json
import logging
import os
import random
import sys
import types
from pathlib import Path

import pytest
from pydantic import ValidationError

ROOT = Path(__file__).resolve().parents[2]
sys.modules.pop("app", None)
sys.path.insert(0, str(ROOT / "pleiades-worker"))
from app import config as cfg  # noqa: E402
from app.config import WorkerSettings  # noqa: E402

_ENV_VARS = (
    "WORKER_NAME", "NODE_NAME", "PLEIADES_WORKER_TOKEN", "PLEIADES_NODE_TOKEN",
    "PLEIADES_WORKER_RUNTIME", "PLEIADES_WORKER_RUNTIME_PREFERENCE",
    "PLEIADES_VLLM_URL", "PLEIADES_VLLM_API_KEY",
)


@pytest.fixture(autouse=True)
def clean_env(monkeypatch, tmp_path):
    for name in _ENV_VARS:
        monkeypatch.delenv(name, raising=False)
    # Avoid reading the repository .env and any real user config.
    monkeypatch.chdir(tmp_path)
    home = tmp_path / "home"
    appdata = tmp_path / "appdata"
    home.mkdir()
    appdata.mkdir()
    monkeypatch.setenv("HOME", str(home))
    monkeypatch.setenv("USERPROFILE", str(home))
    monkeypatch.setenv("APPDATA", str(appdata))
    return tmp_path


def fake_os(monkeypatch, name):
    monkeypatch.setattr(cfg, "os", types.SimpleNamespace(name=name, environ=os.environ))


# --- legacy variable fallback ---------------------------------------------

def test_new_variables_are_used(monkeypatch):
    monkeypatch.setenv("WORKER_NAME", "w-new")
    monkeypatch.setenv("PLEIADES_WORKER_TOKEN", "tok-new")
    s = WorkerSettings()
    assert (s.worker_name, s.worker_token) == ("w-new", "tok-new")


def test_legacy_variables_fall_back_with_warning_without_value(monkeypatch, caplog):
    monkeypatch.setenv("NODE_NAME", "old-name-xyz")
    monkeypatch.setenv("PLEIADES_NODE_TOKEN", "old-secret-token-123")
    with caplog.at_level(logging.WARNING, logger=cfg._logger.name):
        s = WorkerSettings()
    assert s.worker_name == "old-name-xyz"
    assert s.worker_token == "old-secret-token-123"
    text = caplog.text
    assert "PLEIADES_WORKER_TOKEN" in text and "WORKER_NAME" in text
    assert "old-secret-token-123" not in text
    assert "old-name-xyz" not in text


def test_new_variable_wins_over_legacy_and_no_warning(monkeypatch, caplog):
    monkeypatch.setenv("WORKER_NAME", "new")
    monkeypatch.setenv("NODE_NAME", "old")
    monkeypatch.setenv("PLEIADES_WORKER_TOKEN", "tn")
    monkeypatch.setenv("PLEIADES_NODE_TOKEN", "to")
    with caplog.at_level(logging.WARNING, logger=cfg._logger.name):
        s = WorkerSettings()
    assert (s.worker_name, s.worker_token) == ("new", "tn")
    assert caplog.text == ""


def test_legacy_variable_from_dotenv_file(clean_env):
    (clean_env / ".env").write_text("NODE_NAME=from-dotenv\n")
    assert WorkerSettings().worker_name == "from-dotenv"


def test_defaults_without_any_variable():
    s = WorkerSettings()
    assert s.worker_name == "pleiades-worker-local"
    assert s.worker_runtime == "auto"


# --- PLEIADES_WORKER_RUNTIME ------------------------------------------------

@pytest.mark.parametrize("raw,expected", [
    ("auto", "auto"), ("ollama", "ollama"), ("vllm", "vllm"),
    ("VLLM", "vllm"), ("  Ollama ", "ollama"), ("", "auto"),
])
def test_valid_runtime_values(monkeypatch, raw, expected):
    monkeypatch.setenv("PLEIADES_WORKER_RUNTIME", raw)
    assert WorkerSettings().worker_runtime == expected


@pytest.mark.parametrize("raw", ["llama", "vllm,ollama", "tgi", "1", "auto!"])
def test_invalid_runtime_rejected_and_lists_accepted_values(monkeypatch, raw):
    monkeypatch.setenv("PLEIADES_WORKER_RUNTIME", raw)
    with pytest.raises(ValidationError) as exc:
        WorkerSettings()
    msg = str(exc.value)
    assert "PLEIADES_WORKER_RUNTIME" in msg
    for accepted in ("auto", "ollama", "vllm"):
        assert accepted in msg


def test_random_runtime_values_seeded(monkeypatch):
    rng = random.Random(1234)
    alphabet = "abcdefghijklmnopqrstuvwxyz,-_ 0123"
    for _ in range(60):
        raw = "".join(rng.choice(alphabet) for _ in range(rng.randint(1, 8)))
        monkeypatch.setenv("PLEIADES_WORKER_RUNTIME", raw)
        normalized = raw.strip().lower() or "auto"
        if normalized in cfg.RUNTIME_MODES:
            assert WorkerSettings().worker_runtime == normalized
        else:
            with pytest.raises(ValidationError):
                WorkerSettings()


def test_preference_default_and_normalization(monkeypatch):
    assert WorkerSettings().runtime_preference_list == ["ollama", "vllm"]
    monkeypatch.setenv("PLEIADES_WORKER_RUNTIME_PREFERENCE", "VLLM, bogus, vllm")
    assert WorkerSettings().runtime_preference_list == ["vllm", "ollama"]
    monkeypatch.setenv("PLEIADES_WORKER_RUNTIME_PREFERENCE", "")
    assert WorkerSettings().runtime_preference_list == ["ollama", "vllm"]


def test_vllm_url_default_and_override(monkeypatch):
    assert WorkerSettings().vllm_url == "http://127.0.0.1:8001"
    monkeypatch.setenv("PLEIADES_VLLM_URL", "http://127.0.0.1:9000")
    assert WorkerSettings().vllm_url == "http://127.0.0.1:9000"


# --- config path per OS -----------------------------------------------------

def test_config_dir_windows_uses_appdata(monkeypatch, clean_env):
    fake_os(monkeypatch, "nt")
    expected = clean_env / "appdata" / "Pleiades"
    assert cfg.config_dir() == expected
    assert cfg.config_path() == expected / "worker-config.json"
    assert cfg.legacy_config_path() == expected / "node-config.json"


def test_config_dir_linux_uses_home_dot_pleiades(monkeypatch, clean_env):
    fake_os(monkeypatch, "posix")
    expected = Path.home() / ".pleiades"
    assert Path.home() == clean_env / "home"
    assert cfg.config_dir() == expected
    assert cfg.config_path() == expected / "worker-config.json"


# --- worker-config.json vs node-config.json ---------------------------------

@pytest.fixture
def posix_dir(monkeypatch):
    fake_os(monkeypatch, "posix")
    d = cfg.config_dir()
    d.mkdir(parents=True)
    return d


def test_load_empty_when_no_files(posix_dir):
    assert cfg.load_local_config() == {}


def test_load_prefers_worker_config(posix_dir):
    (posix_dir / "worker-config.json").write_text(json.dumps({"worker_id": "new"}))
    (posix_dir / "node-config.json").write_text(json.dumps({"node_id": "old"}))
    assert cfg.load_local_config() == {"worker_id": "new"}


def test_legacy_config_migrates_keys_and_warns(posix_dir, caplog):
    (posix_dir / "node-config.json").write_text(json.dumps({
        "node_id": "n1", "node_name": "box", "node_console_api_key": "k", "other": 5,
    }))
    with caplog.at_level(logging.WARNING, logger=cfg._logger.name):
        data = cfg.load_local_config()
    assert data == {"worker_id": "n1", "worker_name": "box",
                    "worker_console_api_key": "k", "other": 5}
    assert "node-config.json" in caplog.text


def test_legacy_migration_keeps_existing_new_key(posix_dir):
    (posix_dir / "node-config.json").write_text(json.dumps({"node_id": "o", "worker_id": "w"}))
    assert cfg.load_local_config()["worker_id"] == "w"
    assert "node_id" not in cfg.load_local_config()


def test_save_always_writes_worker_config_and_round_trips(posix_dir):
    (posix_dir / "node-config.json").write_text(json.dumps({"node_id": "n1"}))
    data = cfg.load_local_config()
    cfg.save_local_config(data)
    assert json.loads((posix_dir / "worker-config.json").read_text()) == {"worker_id": "n1"}
    # Legacy file is left untouched and worker-config.json now takes precedence.
    assert json.loads((posix_dir / "node-config.json").read_text()) == {"node_id": "n1"}
    assert cfg.load_local_config() == {"worker_id": "n1"}


def test_save_creates_missing_directory(monkeypatch):
    fake_os(monkeypatch, "posix")
    cfg.save_local_config({"worker_id": "x"})
    assert cfg.config_path().exists()
    assert not cfg.legacy_config_path().exists()


def test_random_legacy_configs_migrate_seeded(posix_dir):
    rng = random.Random(7)
    legacy_keys = list(cfg._LEGACY_CONFIG_KEYS)
    for i in range(30):
        original = {k: f"v{i}-{k}" for k in legacy_keys if rng.random() < 0.6}
        original["extra"] = i
        (posix_dir / "node-config.json").write_text(json.dumps(original))
        migrated = cfg.load_local_config()
        assert not set(migrated) & set(legacy_keys)
        for old, new in cfg._LEGACY_CONFIG_KEYS.items():
            if old in original:
                assert migrated[new] == original[old]
        assert migrated["extra"] == i
