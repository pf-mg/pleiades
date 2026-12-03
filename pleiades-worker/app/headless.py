import argparse
import asyncio
import httpx
import uvicorn
from contextlib import asynccontextmanager
from fastapi import FastAPI
from .config import WorkerSettings, load_local_config, save_local_config
from .executor import WorkerExecutor
from .heartbeat import build_advertisement, heartbeat_loop, is_strict, post_with_fallback, worker_identity
from .local_api import build_router
from .logging_config import configure_logging
from .prompt_console import ensure_console_key
from .runtime.ollama import OllamaRuntime
from .runtime.registry import RuntimeRegistry
from .runtime.vllm import VllmRuntime
from .server_model_policy import fetch_server_allowed_models


def build_registry(settings: WorkerSettings) -> RuntimeRegistry:
    """The only place adapters are created. The registry probes them according to the runtime mode."""
    return RuntimeRegistry(
        {
            "ollama": OllamaRuntime(settings.ollama_url, settings.ollama_timeout_seconds),
            "vllm": VllmRuntime(settings.vllm_url, settings.vllm_api_key or None, settings.ollama_timeout_seconds),
        },
        mode=settings.worker_runtime,
        preference=settings.runtime_preference_list,
    )


configure_logging()
settings = WorkerSettings()
registry = build_registry(settings)
server_policy = fetch_server_allowed_models(settings)

# Latest per-runtime security reports, refreshed with every advertisement (register and heartbeat).
security_reports: dict[str, dict] = {}


def runtime_blocked(runtime_name: str) -> bool:
    """Strict mode blocks execution on a runtime whose latest report is missing or not safe_to_use."""
    if not is_strict(settings):
        return False
    return not security_reports.get(runtime_name, {}).get("safe_to_use", False)


executor = WorkerExecutor(registry, [], server_policy.get("allowed_models", []), runtime_blocked=runtime_blocked)
cfg = load_local_config()


def apply_advertisement(ad: dict) -> None:
    """Keep the executor's security verdicts and shared-model set in step with what is advertised."""
    security_reports.clear()
    security_reports.update(ad.get("security", {}))
    executor.locally_shared_models = set(ad.get("locally_shared_models", []))


# The wire format (routes and the `node_id`/`node_name` body keys) keeps the
# legacy names as a fallback for older Servers.
async def register_worker() -> str:
    worker_id = cfg.get("worker_id")
    ad = await asyncio.to_thread(build_advertisement, settings, registry)
    apply_advertisement(ad)
    async with httpx.AsyncClient(timeout=20, trust_env=False) as client:
        res = await post_with_fallback(
            client,
            settings,
            "/worker/register",
            "/register",
            {
                **worker_identity(worker_id, settings.worker_name),
                "local_api_url": settings.advertised_local_api_url,
                **ad,
            },
        )
        res.raise_for_status()
    data = res.json()
    worker_id = data.get("worker_id") or data["node_id"]
    cfg.update({
        "worker_id": worker_id,
        "worker_name": settings.worker_name,
        "pleiades_api_url": settings.pleiades_api_url,
        "ollama_url": settings.ollama_url,
        "vllm_url": settings.vllm_url,
        "worker_runtime": settings.worker_runtime,
        "local_api_bind": settings.local_api_bind,
        "local_api_port": settings.local_api_port,
        "local_api_url": settings.advertised_local_api_url,
        "local_api_shared_secret": data["local_api_shared_secret"],
        "share_all_models": settings.share_all_models,
        "allowed_models": ad["locally_shared_models"],
    })
    save_local_config(cfg)
    ensure_console_key(settings, worker_id)
    return worker_id


@asynccontextmanager
async def lifespan(app: FastAPI):
    worker_id = await register_worker()
    task = asyncio.create_task(heartbeat_loop(settings, worker_id, registry, on_advertisement=apply_advertisement))
    yield
    task.cancel()


app = FastAPI(title="PLEIADES Worker", lifespan=lifespan)
app.include_router(build_router(None, executor, lambda: load_local_config().get("local_api_shared_secret")))


def main(argv: list[str] | None = None):
    parser = argparse.ArgumentParser(prog="python -m app.headless", description="Run the PLEIADES Worker (headless).")
    parser.parse_args(argv)
    uvicorn.run(app, host=settings.local_api_bind, port=settings.local_api_port)


if __name__ == "__main__":
    main()
