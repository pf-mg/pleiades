import json
import logging
import os
import stat
from pathlib import Path
from pydantic import Field, field_validator, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict

_logger = logging.getLogger(__name__)

RUNTIME_MODES = ("auto", "ollama", "vllm")
KNOWN_RUNTIMES = ("ollama", "vllm")

CONFIG_FILENAME = "worker-config.json"
LEGACY_CONFIG_FILENAME = "node-config.json"

# New variable name -> legacy variable name (Transition_Period aliases).
LEGACY_ENV_MAP = {
    "PLEIADES_WORKER_TOKEN": "PLEIADES_NODE_TOKEN",
    "WORKER_NAME": "NODE_NAME",
}

# Legacy key in the local config file -> new key.
_LEGACY_CONFIG_KEYS = {
    "node_id": "worker_id",
    "node_name": "worker_name",
    "node_console_application_id": "worker_console_application_id",
    "node_console_api_key": "worker_console_api_key",
    "node_console_api_key_prefix": "worker_console_api_key_prefix",
}


def config_dir() -> Path:
    if os.name == "nt":
        return Path(os.environ.get("APPDATA", ".")) / "Pleiades"
    return Path.home() / ".pleiades"


def config_path() -> Path:
    return config_dir() / CONFIG_FILENAME


def legacy_config_path() -> Path:
    return config_dir() / LEGACY_CONFIG_FILENAME


class WorkerSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")
    pleiades_api_url: str = Field("http://localhost:8000", alias="PLEIADES_API_URL")
    ollama_url: str = Field("http://127.0.0.1:11434", alias="OLLAMA_URL")
    worker_name: str = Field("pleiades-worker-local", alias="WORKER_NAME")
    worker_token: str = Field("demo-worker-token", alias="PLEIADES_WORKER_TOKEN")
    local_api_bind: str = Field("127.0.0.1", alias="PLEIADES_LOCAL_API_BIND")
    local_api_port: int = Field(7842, alias="PLEIADES_LOCAL_API_PORT")
    local_api_url: str | None = Field(None, alias="PLEIADES_LOCAL_API_URL")
    share_all_models: bool = Field(False, alias="PLEIADES_SHARE_ALL_MODELS")
    allowed_models: str = Field("", alias="PLEIADES_ALLOWED_MODELS")
    strict_local_ollama: bool = Field(True, alias="PLEIADES_STRICT_LOCAL_OLLAMA")
    warn_only_ollama_security: bool = Field(False, alias="PLEIADES_WARN_ONLY_OLLAMA_SECURITY")
    ollama_timeout_seconds: int = Field(120, alias="PLEIADES_OLLAMA_TIMEOUT_SECONDS")
    disable_env_proxy_for_ollama: bool = Field(True, alias="PLEIADES_DISABLE_ENV_PROXY_FOR_OLLAMA")
    display_prompts: bool = Field(False, alias="PLEIADES_DISPLAY_PROMPTS")
    display_responses: bool = Field(False, alias="PLEIADES_DISPLAY_RESPONSES")
    worker_runtime: str = Field("auto", alias="PLEIADES_WORKER_RUNTIME")
    vllm_url: str = Field("http://127.0.0.1:8001", alias="PLEIADES_VLLM_URL")
    vllm_api_key: str = Field("", alias="PLEIADES_VLLM_API_KEY", repr=False)
    runtime_preference: str = Field("ollama,vllm", alias="PLEIADES_WORKER_RUNTIME_PREFERENCE")

    @field_validator("worker_runtime", mode="before")
    @classmethod
    def _validate_worker_runtime(cls, value):
        mode = str(value).strip().lower() if value is not None else "auto"
        mode = mode or "auto"
        if mode not in RUNTIME_MODES:
            raise ValueError(
                f"Invalid PLEIADES_WORKER_RUNTIME={value!r}. Accepted values: {', '.join(RUNTIME_MODES)}"
            )
        return mode

    @property
    def runtime_preference_list(self) -> list[str]:
        """Runtime names in precedence order; unknown names dropped, missing ones appended."""
        order: list[str] = []
        for item in self.runtime_preference.split(","):
            name = item.strip().lower()
            if name in KNOWN_RUNTIMES and name not in order:
                order.append(name)
        for name in KNOWN_RUNTIMES:
            if name not in order:
                order.append(name)
        return order

    @model_validator(mode="before")
    @classmethod
    def _apply_legacy_env(cls, data):
        """Fall back to the legacy variable when the new one is unset.

        The warning names only the new variable and never logs the value.
        """
        if not isinstance(data, dict):
            return data
        lowered = {str(k).lower(): k for k in data}
        # The env source drops names with no matching field (extra="ignore"),
        # so legacy process variables must be read from os.environ directly.
        env = {k.lower(): v for k, v in os.environ.items()}
        for new, legacy in LEGACY_ENV_MAP.items():
            if new.lower() in lowered or new.lower() in env:
                continue
            if legacy.lower() in lowered:
                value = data[lowered[legacy.lower()]]
            elif legacy.lower() in env:
                value = env[legacy.lower()]
            else:
                continue
            _logger.warning("Deprecated environment variable in use; set %s instead", new)
            data[new] = value
        return data

    @property
    def advertised_local_api_url(self) -> str:
        return self.local_api_url or f"http://{self.local_api_bind}:{self.local_api_port}"


def _migrate_legacy_keys(data: dict) -> dict:
    migrated = dict(data)
    for old, new in _LEGACY_CONFIG_KEYS.items():
        if old in migrated:
            value = migrated.pop(old)
            migrated.setdefault(new, value)
    return migrated


def load_local_config() -> dict:
    path = config_path()
    if path.exists():
        return json.loads(path.read_text())
    legacy = legacy_config_path()
    if legacy.exists():
        _logger.warning("Deprecated config file %s in use; it will be saved as %s", LEGACY_CONFIG_FILENAME, CONFIG_FILENAME)
        return _migrate_legacy_keys(json.loads(legacy.read_text()))
    return {}


def save_local_config(data: dict) -> None:
    path = config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2))
    if os.name != "nt":
        path.chmod(stat.S_IRUSR | stat.S_IWUSR)
