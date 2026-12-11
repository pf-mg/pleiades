import asyncio
import logging
import httpx
from .config import KNOWN_RUNTIMES, WorkerSettings
from .security import validate_runtime_security
from .sharing_policy import shared_models

logger = logging.getLogger(__name__)

HEARTBEAT_INTERVAL_SECONDS = 15


def is_strict(settings: WorkerSettings) -> bool:
    return bool(settings.strict_local_ollama and not settings.warn_only_ollama_security)


def _runtime_url(settings: WorkerSettings, adapter) -> str:
    return getattr(adapter, "base_url", None) or (settings.vllm_url if adapter.name == "vllm" else settings.ollama_url)


def build_advertisement(settings: WorkerSettings, registry) -> dict:
    """Refresh the registry and build the model/security part of register and heartbeat bodies.

    Blocking (probes runtimes); call from a thread in async code. Never includes the vLLM API key.
    """
    registry.refresh()
    strict = is_strict(settings)
    security: dict[str, dict] = {
        name: {"runtime": name, "safe_to_use": False, "warnings": ["runtime_unavailable"]} for name in KNOWN_RUNTIMES
    }
    usable: dict[str, list[str]] = {}
    for adapter in registry.active_runtimes():
        report = validate_runtime_security(adapter, _runtime_url(settings, adapter), strict=strict)
        security[adapter.name] = report
        if strict and not report["safe_to_use"]:
            usable[adapter.name] = []  # strict: unsafe runtime advertises nothing
            continue
        if not report["safe_to_use"]:
            logger.warning("Runtime %s is not safe (%s); advertising anyway (warn-only mode)", adapter.name, report["warnings"])
        usable[adapter.name] = registry.models_for(adapter.name)

    models: list[dict] = []
    owner: dict[str, str] = {}
    for runtime in settings.runtime_preference_list:
        for name in usable.get(runtime, []):
            if name in owner:
                logger.warning("Model %s served by both %s and %s; advertising only %s", name, owner[name], runtime, owner[name])
                continue
            owner[name] = runtime
            models.append({"name": name, "runtime": runtime})
    names = [m["name"] for m in models]
    return {
        "models": models,
        "local_models": names,
        "locally_shared_models": shared_models(names, settings.share_all_models, settings.allowed_models),
        "security": security,
        "ollama_security": security["ollama"],
    }


def worker_identity(worker_id: str | None, worker_name: str | None = None) -> dict:
    """New and legacy identity keys, sent together during the transition."""
    body = {"worker_id": worker_id, "node_id": worker_id}
    if worker_name is not None:
        body.update({"worker_name": worker_name, "node_name": worker_name})
    return body


async def post_with_fallback(client: httpx.AsyncClient, settings: WorkerSettings, path: str, legacy_path: str, body: dict):
    """POST to the /worker/* route; on 404 retry the legacy route (old Server)."""
    base = settings.pleiades_api_url.rstrip("/")
    headers = {"Authorization": f"Bearer {settings.worker_token}"}
    res = await client.post(f"{base}{path}", headers=headers, json=body)
    if res.status_code == 404:
        logger.warning("Server has no %s (older Server); falling back to legacy route %s", path, legacy_path)
        res = await client.post(f"{base}{legacy_path}", headers=headers, json=body)
    return res


async def heartbeat_loop(settings: WorkerSettings, worker_id: str, registry, on_advertisement=None):
    """`on_advertisement(ad)` is called with each fresh advertisement (local executor state)."""
    while True:
        try:
            ad = await asyncio.to_thread(build_advertisement, settings, registry)
            if on_advertisement is not None:
                on_advertisement(ad)
            async with httpx.AsyncClient(timeout=10, trust_env=False) as client:
                await post_with_fallback(
                    client,
                    settings,
                    "/worker/heartbeat",
                    "/heartbeat",
                    {**worker_identity(worker_id), "local_api_url": settings.advertised_local_api_url, **ad},
                )
        except Exception as exc:
            logger.warning("Heartbeat failed: %s", type(exc).__name__)
        await asyncio.sleep(HEARTBEAT_INTERVAL_SECONDS)
