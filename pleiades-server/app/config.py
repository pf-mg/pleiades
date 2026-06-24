from functools import lru_cache
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    admin_api_key: str = Field("demo-admin-key", alias="PLEIADES_ADMIN_API_KEY")
    node_token: str = Field("demo-node-token", alias="PLEIADES_NODE_TOKEN")
    server_secret: str = Field("change-me", alias="PLEIADES_SERVER_SECRET")
    auth_enabled: bool = Field(True, alias="PLEIADES_AUTH_ENABLED")
    db_path: str = Field("./data/pleiades.db", alias="PLEIADES_DB_PATH")
    redis_url: str = Field("redis://localhost:6379/0", alias="REDIS_URL")

    create_demo_application: bool = Field(True, alias="PLEIADES_CREATE_DEMO_APPLICATION")
    demo_application_name: str = Field("dashboard-demo", alias="PLEIADES_DEMO_APPLICATION_NAME")
    demo_application_key: str = Field("demo-application-key", alias="PLEIADES_DEMO_APPLICATION_KEY")
    create_demo_model_whitelist: bool = Field(True, alias="PLEIADES_CREATE_DEMO_MODEL_WHITELIST")
    demo_allowed_models: str = Field("qwen2.5:14b,llama3.1:8b", alias="PLEIADES_DEMO_ALLOWED_MODELS")
    node_console_app_prefix: str = Field("pleiades-node-console", alias="PLEIADES_NODE_CONSOLE_APP_PREFIX")

    heartbeat_interval_seconds: int = Field(15, alias="PLEIADES_HEARTBEAT_INTERVAL_SECONDS")
    node_timeout_seconds: int = Field(60, alias="PLEIADES_NODE_TIMEOUT_SECONDS")
    node_hard_timeout_seconds: int = Field(300, alias="PLEIADES_NODE_HARD_TIMEOUT_SECONDS")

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


@lru_cache
def get_settings() -> Settings:
    return Settings()
