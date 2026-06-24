import asyncio
import httpx
import uvicorn
from contextlib import asynccontextmanager
from fastapi import FastAPI
from .config import NodeSettings, load_local_config, save_local_config
from .executor import NodeExecutor
from .heartbeat import heartbeat_loop
from .local_api import build_router
from .ollama_security import validate_ollama_security
from .prompt_console import ensure_console_key
from .runtime.ollama import OllamaRuntime
from .server_model_policy import fetch_server_allowed_models
from .sharing_policy import shared_models


settings = NodeSettings()
runtime = OllamaRuntime(settings.ollama_url, settings.ollama_timeout_seconds)
security = validate_ollama_security(settings.ollama_url)
try:
    local_models = runtime.list_models() if security["safe_to_use"] or settings.warn_only_ollama_security else []
except Exception:
    local_models = []
shared = shared_models(local_models, settings.share_all_models, settings.allowed_models)
server_policy = fetch_server_allowed_models(settings)
executor = NodeExecutor(runtime, shared, server_policy.get("allowed_models", []))
cfg = load_local_config()


async def register_node() -> str:
    node_id = cfg.get("node_id")
    async with httpx.AsyncClient(timeout=20, trust_env=False) as client:
        res = await client.post(
            f"{settings.pleiades_api_url.rstrip('/')}/register",
            headers={"Authorization": f"Bearer {settings.node_token}"},
            json={
                "node_id": node_id,
                "node_name": settings.node_name,
                "local_api_url": settings.advertised_local_api_url,
                "ollama_security": security,
            },
        )
        res.raise_for_status()
    data = res.json()
    cfg.update({
        "node_id": data["node_id"],
        "node_name": settings.node_name,
        "pleiades_api_url": settings.pleiades_api_url,
        "ollama_url": settings.ollama_url,
        "local_api_bind": settings.local_api_bind,
        "local_api_port": settings.local_api_port,
        "local_api_url": settings.advertised_local_api_url,
        "local_api_shared_secret": data["local_api_shared_secret"],
        "share_all_models": settings.share_all_models,
        "allowed_models": shared,
    })
    save_local_config(cfg)
    ensure_console_key(settings, data["node_id"])
    return data["node_id"]


@asynccontextmanager
async def lifespan(app: FastAPI):
    node_id = await register_node()
    task = asyncio.create_task(heartbeat_loop(settings, node_id, local_models, shared, security))
    yield
    task.cancel()


app = FastAPI(title="PLEIADES Node", lifespan=lifespan)
app.include_router(build_router(None, executor, lambda: load_local_config().get("local_api_shared_secret")))


def main():
    uvicorn.run(app, host=settings.local_api_bind, port=settings.local_api_port)


if __name__ == "__main__":
    main()
