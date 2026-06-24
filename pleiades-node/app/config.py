import json
import os
import stat
from pathlib import Path
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


def config_path() -> Path:
    if os.name == "nt":
        return Path(os.environ.get("APPDATA", ".")) / "Pleiades" / "node-config.json"
    return Path.home() / ".pleiades" / "node-config.json"


class NodeSettings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")
    pleiades_api_url: str = Field("http://localhost:8000", alias="PLEIADES_API_URL")
    ollama_url: str = Field("http://127.0.0.1:11434", alias="OLLAMA_URL")
    node_name: str = Field("pleiades-node-local", alias="NODE_NAME")
    node_token: str = Field("demo-node-token", alias="PLEIADES_NODE_TOKEN")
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

    @property
    def advertised_local_api_url(self) -> str:
        return self.local_api_url or f"http://{self.local_api_bind}:{self.local_api_port}"


def load_local_config() -> dict:
    path = config_path()
    if path.exists():
        return json.loads(path.read_text())
    return {}


def save_local_config(data: dict) -> None:
    path = config_path()
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2))
    if os.name != "nt":
        path.chmod(stat.S_IRUSR | stat.S_IWUSR)
