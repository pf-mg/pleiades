import json
import logging
import os
from functools import lru_cache
from pathlib import Path
from typing import Mapping, Optional

from pydantic import Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_logger = logging.getLogger(__name__)


def legacy_map_path() -> Path:
    """Local mapping file, kept outside Git: ``~/.neutrality/legacy-env.json``."""
    return Path.home() / ".neutrality" / "legacy-env.json"


def load_legacy_map(path: Optional[Path] = None) -> dict:
    """Load the ``new name -> legacy name`` mapping.

    Returns an empty mapping (no fallback) when the file is missing, unreadable,
    not valid JSON, or not a flat JSON object of strings. Never logs the contents.
    """
    target = path if path is not None else legacy_map_path()
    try:
        data = json.loads(Path(target).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {k: v for k, v in data.items() if isinstance(k, str) and isinstance(v, str) and v}


def read_setting(
    new: str,
    legacy_map: Optional[Mapping[str, str]] = None,
    env: Optional[Mapping[str, str]] = None,
    log: Optional[logging.Logger] = None,
) -> Optional[str]:
    """Read a setting; the new variable wins, then the mapped legacy one, else None.

    The deprecation warning names only the new variable.
    """
    env = os.environ if env is None else env
    if env.get(new) is not None:
        return env[new]
    mapping = load_legacy_map() if legacy_map is None else legacy_map
    legacy = mapping.get(new)
    if legacy and env.get(legacy) is not None:
        (log or _logger).warning("Deprecated environment variable in use; set %s instead", new)
        return env[legacy]
    return None


# New variable name -> legacy variable name. Used by Settings for the transition period.
_BUILTIN_LEGACY_MAP = {
    "PLEIADES_WORKER_TOKEN": "PLEIADES_NODE_TOKEN",
    "WORKER_NAME": "NODE_NAME",
    "PLEIADES_WORKER_CONSOLE_APP_PREFIX": "PLEIADES_NODE_CONSOLE_APP_PREFIX",
    "PLEIADES_WORKER_TIMEOUT_SECONDS": "PLEIADES_NODE_TIMEOUT_SECONDS",
    "PLEIADES_WORKER_HARD_TIMEOUT_SECONDS": "PLEIADES_NODE_HARD_TIMEOUT_SECONDS",
}


def effective_legacy_map() -> dict:
    """Built-in map combined with the optional external map (external wins on conflicts)."""
    return {**_BUILTIN_LEGACY_MAP, **load_legacy_map()}


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    admin_api_key: str = Field("demo-admin-key", alias="PLEIADES_ADMIN_API_KEY")
    worker_token: str = Field("demo-worker-token", alias="PLEIADES_WORKER_TOKEN")
    server_secret: str = Field("change-me", alias="PLEIADES_SERVER_SECRET")
    auth_enabled: bool = Field(True, alias="PLEIADES_AUTH_ENABLED")
    db_path: str = Field("./data/pleiades.db", alias="PLEIADES_DB_PATH")
    redis_url: str = Field("redis://localhost:6379/0", alias="REDIS_URL")

    create_demo_application: bool = Field(True, alias="PLEIADES_CREATE_DEMO_APPLICATION")
    demo_application_name: str = Field("dashboard-demo", alias="PLEIADES_DEMO_APPLICATION_NAME")
    demo_application_key: str = Field("demo-application-key", alias="PLEIADES_DEMO_APPLICATION_KEY")
    create_demo_model_whitelist: bool = Field(True, alias="PLEIADES_CREATE_DEMO_MODEL_WHITELIST")
    demo_allowed_models: str = Field("qwen2.5:14b,llama3.1:8b", alias="PLEIADES_DEMO_ALLOWED_MODELS")
    worker_console_app_prefix: str = Field("pleiades-worker-console", alias="PLEIADES_WORKER_CONSOLE_APP_PREFIX")
    worker_name: str = Field("pleiades-worker-local", alias="WORKER_NAME")

    heartbeat_interval_seconds: int = Field(15, alias="PLEIADES_HEARTBEAT_INTERVAL_SECONDS")
    worker_timeout_seconds: int = Field(60, alias="PLEIADES_WORKER_TIMEOUT_SECONDS")
    worker_hard_timeout_seconds: int = Field(300, alias="PLEIADES_WORKER_HARD_TIMEOUT_SECONDS")

    # Legacy names, read only as fallback (see _apply_legacy_fallback).
    legacy_node_token: Optional[str] = Field(None, alias="PLEIADES_NODE_TOKEN")
    legacy_node_name: Optional[str] = Field(None, alias="NODE_NAME")
    legacy_node_console_app_prefix: Optional[str] = Field(None, alias="PLEIADES_NODE_CONSOLE_APP_PREFIX")
    legacy_node_timeout_seconds: Optional[str] = Field(None, alias="PLEIADES_NODE_TIMEOUT_SECONDS")
    legacy_node_hard_timeout_seconds: Optional[str] = Field(None, alias="PLEIADES_NODE_HARD_TIMEOUT_SECONDS")

    store_prompts: bool = Field(False, alias="PLEIADES_STORE_PROMPTS")
    store_responses: bool = Field(False, alias="PLEIADES_STORE_RESPONSES")
    store_file_text: bool = Field(False, alias="PLEIADES_STORE_FILE_TEXT")
    store_raw_payloads: bool = Field(False, alias="PLEIADES_STORE_RAW_PAYLOADS")
    log_prompts: bool = Field(False, alias="PLEIADES_LOG_PROMPTS")
    log_responses: bool = Field(False, alias="PLEIADES_LOG_RESPONSES")
    log_file_text: bool = Field(False, alias="PLEIADES_LOG_FILE_TEXT")
    log_raw_payloads: bool = Field(False, alias="PLEIADES_LOG_RAW_PAYLOADS")
    display_prompts: bool = Field(False, alias="PLEIADES_DISPLAY_PROMPTS")
    display_responses: bool = Field(False, alias="PLEIADES_DISPLAY_RESPONSES")
    display_file_text: bool = Field(False, alias="PLEIADES_DISPLAY_FILE_TEXT")
    display_raw_payloads: bool = Field(False, alias="PLEIADES_DISPLAY_RAW_PAYLOADS")

    @model_validator(mode="before")
    @classmethod
    def _apply_legacy_fallback(cls, data):
        """New variable wins; otherwise use the mapped legacy one (warning never shows the value)."""
        if not isinstance(data, dict):
            return data
        mapping = effective_legacy_map()
        merged = dict(data)
        for new in _BUILTIN_LEGACY_MAP:
            value = read_setting(new, mapping, env=data)
            if value is not None:
                merged[new] = value
        return merged

    # Backward-compatible attribute names (renamed in task 4.4).
    @property
    def node_token(self) -> str:
        return self.worker_token

    @property
    def node_console_app_prefix(self) -> str:
        return self.worker_console_app_prefix

    @property
    def node_timeout_seconds(self) -> int:
        return self.worker_timeout_seconds

    @property
    def node_hard_timeout_seconds(self) -> int:
        return self.worker_hard_timeout_seconds


@lru_cache
def get_settings() -> Settings:
    return Settings()
