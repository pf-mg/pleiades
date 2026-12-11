"""Env var fallback (new wins, legacy as fallback, default otherwise).

Property 1: Fallback de variável de ambiente.
Property 2: Aviso de depreciação nunca expõe o valor.
Also covers the legacy console prefix (existing Applications keep authenticating).

**Validates: Requirements 2.1, 2.2, 2.3, 2.5, 2.7**

No hypothesis in this environment, so the properties are checked over a
parametrized set of values, including secret-looking ones.
"""
import logging

import pytest

from server.legacy import config
from server.legacy.config import _BUILTIN_LEGACY_MAP, Settings, read_setting
from server.legacy.worker_console import normalize_application_type

VALUES = [
    "x",
    "s3cr3t-Value_123",
    "sk-live-ABCDEF0123456789",
    "pleiades-node-console",
    "a b c",
    "tok/en+with=chars==",
    "123456",
]
PAIRS = sorted(_BUILTIN_LEGACY_MAP.items())
LOGGER = "server.legacy.config"


@pytest.fixture(autouse=True)
def clean_env(monkeypatch):
    """Remove every new/legacy name (conftest forces some) and any external map."""
    for new, legacy in _BUILTIN_LEGACY_MAP.items():
        monkeypatch.delenv(new, raising=False)
        monkeypatch.delenv(legacy, raising=False)
    monkeypatch.setattr(config, "load_legacy_map", lambda path=None: {})
    return monkeypatch


@pytest.mark.parametrize("new,legacy", PAIRS)
@pytest.mark.parametrize("value", VALUES)
def test_new_wins_over_legacy(clean_env, new, legacy, value):
    clean_env.setenv(new, value)
    clean_env.setenv(legacy, "legacy-" + value)
    assert read_setting(new, _BUILTIN_LEGACY_MAP) == value
    assert read_setting(new, _BUILTIN_LEGACY_MAP, env={new: value}) == value


@pytest.mark.parametrize("new,legacy", PAIRS)
@pytest.mark.parametrize("value", VALUES)
def test_legacy_used_when_new_absent(clean_env, new, legacy, value):
    clean_env.setenv(legacy, value)
    assert read_setting(new, _BUILTIN_LEGACY_MAP) == value


@pytest.mark.parametrize("new,legacy", PAIRS)
def test_absent_both_returns_none(clean_env, new, legacy):
    assert read_setting(new, _BUILTIN_LEGACY_MAP) is None


@pytest.mark.parametrize("new,legacy", PAIRS)
@pytest.mark.parametrize("value", VALUES)
def test_warning_names_new_only_and_never_value(clean_env, caplog, new, legacy, value):
    clean_env.setenv(legacy, value)
    with caplog.at_level(logging.WARNING, logger=LOGGER):
        assert read_setting(new, _BUILTIN_LEGACY_MAP) == value
    records = [r for r in caplog.records if r.name == LOGGER]
    assert records
    for r in records:
        text = r.getMessage()
        assert new in text
        assert legacy not in text
        assert value not in text


@pytest.mark.parametrize("new,legacy", PAIRS)
def test_no_warning_when_new_present_or_absent(clean_env, caplog, new, legacy):
    with caplog.at_level(logging.WARNING, logger=LOGGER):
        read_setting(new, _BUILTIN_LEGACY_MAP)
        clean_env.setenv(new, "v")
        clean_env.setenv(legacy, "old")
        read_setting(new, _BUILTIN_LEGACY_MAP)
    assert not [r for r in caplog.records if r.name == LOGGER]


def _settings():
    return Settings(_env_file=None)


def test_settings_new_name_wins(clean_env):
    clean_env.setenv("PLEIADES_WORKER_TOKEN", "new-token")
    clean_env.setenv("PLEIADES_NODE_TOKEN", "old-token")
    assert _settings().worker_token == "new-token"


def test_settings_legacy_fallback_with_safe_warning(clean_env, caplog):
    clean_env.setenv("PLEIADES_NODE_TOKEN", "old-secret-token")
    clean_env.setenv("NODE_NAME", "old-name")
    with caplog.at_level(logging.WARNING, logger=LOGGER):
        s = _settings()
    assert s.worker_token == "old-secret-token"
    assert s.worker_name == "old-name"
    text = "\n".join(r.getMessage() for r in caplog.records if r.name == LOGGER)
    assert "PLEIADES_WORKER_TOKEN" in text and "WORKER_NAME" in text
    assert "old-secret-token" not in text and "old-name" not in text


def test_settings_defaults_when_both_absent(clean_env):
    s = _settings()
    assert s.worker_token == "demo-worker-token"
    assert s.worker_name == "pleiades-worker-local"
    assert s.worker_console_app_prefix == "pleiades-worker-console"
    assert s.worker_timeout_seconds == 60
    assert s.worker_hard_timeout_seconds == 300


def test_settings_legacy_timeouts(clean_env):
    clean_env.setenv("PLEIADES_NODE_TIMEOUT_SECONDS", "42")
    clean_env.setenv("PLEIADES_NODE_HARD_TIMEOUT_SECONDS", "420")
    s = _settings()
    assert (s.worker_timeout_seconds, s.worker_hard_timeout_seconds) == (42, 420)


def test_legacy_console_prefix_still_resolves(clean_env):
    """Old prefix keeps Applications named pleiades-node-console-* authenticating (2.7)."""
    clean_env.setenv("PLEIADES_NODE_CONSOLE_APP_PREFIX", "pleiades-node-console")
    s = _settings()
    assert s.worker_console_app_prefix == "pleiades-node-console"
    assert s.node_console_app_prefix == "pleiades-node-console"
    assert f"{s.worker_console_app_prefix}-w1" == "pleiades-node-console-w1"


def test_new_console_prefix_wins_over_legacy(clean_env):
    clean_env.setenv("PLEIADES_WORKER_CONSOLE_APP_PREFIX", "new-prefix")
    clean_env.setenv("PLEIADES_NODE_CONSOLE_APP_PREFIX", "pleiades-node-console")
    assert _settings().worker_console_app_prefix == "new-prefix"


def test_legacy_console_application_type_read_as_worker_console():
    assert normalize_application_type("node_console") == "worker_console"
    assert normalize_application_type("worker_console") == "worker_console"
