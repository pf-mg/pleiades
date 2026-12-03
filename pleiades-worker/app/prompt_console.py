import httpx
from .config import WorkerSettings, load_local_config, save_local_config


def ensure_console_key(settings: WorkerSettings, worker_id: str, regenerate: bool = False) -> dict:
    cfg = load_local_config()
    if cfg.get("worker_console_api_key") and not regenerate:
        return cfg
    base = settings.pleiades_api_url.rstrip("/")
    headers = {"Authorization": f"Bearer {settings.worker_token}"}
    # New and legacy identity keys are sent together (Transition_Period).
    body = {
        "worker_id": worker_id, "node_id": worker_id,
        "worker_name": settings.worker_name, "node_name": settings.worker_name,
        "regenerate": regenerate,
    }
    with httpx.Client(timeout=20, trust_env=False) as client:
        res = client.post(f"{base}/worker/console-key", headers=headers, json=body)
        if res.status_code == 404:  # older Server without /worker/* routes
            res = client.post(f"{base}/node/console-key", headers=headers, json=body)
        res.raise_for_status()
    data = res.json()
    if data.get("api_key"):
        cfg.update({
            "worker_console_application_id": data["application_id"],
            "worker_console_api_key": data["api_key"],
            "worker_console_api_key_prefix": data["key_prefix"],
        })
        save_local_config(cfg)
    return cfg | data


def local_model_runtimes(registry) -> dict[str, str]:
    """Model name -> runtime serving it on this worker (preference order breaks ties)."""
    result: dict[str, str] = {}
    for runtime in registry.active_runtimes():
        for name in registry.models_for(runtime.name):
            result.setdefault(name, runtime.name)
    return result


def console_models(settings: WorkerSettings, registry=None) -> list[dict]:
    """Models visible to the console. With a registry, entries served locally get a `runtime` key."""
    cfg = load_local_config()
    with httpx.Client(timeout=20, trust_env=False) as client:
        res = client.get(f"{settings.pleiades_api_url.rstrip('/')}/models", headers={"Authorization": f"Bearer {cfg['worker_console_api_key']}"})
        res.raise_for_status()
    models = res.json().get("data", [])
    if registry is None:
        return models
    runtimes = local_model_runtimes(registry)
    return [{**m, "runtime": runtimes[m["model"]]} if m.get("model") in runtimes else m for m in models]


def console_chat(settings: WorkerSettings, model: str, prompt: str) -> dict:
    cfg = load_local_config()
    with httpx.Client(timeout=120, trust_env=False) as client:
        res = client.post(
            f"{settings.pleiades_api_url.rstrip('/')}/chat",
            headers={"Authorization": f"Bearer {cfg['worker_console_api_key']}"},
            json={"model": model, "prompt": prompt, "session_id": "worker-console-session"},
        )
        res.raise_for_status()
    return res.json()
