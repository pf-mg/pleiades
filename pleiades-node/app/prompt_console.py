import httpx
from .config import NodeSettings, load_local_config, save_local_config


def ensure_console_key(settings: NodeSettings, node_id: str, regenerate: bool = False) -> dict:
    cfg = load_local_config()
    if cfg.get("node_console_api_key") and not regenerate:
        return cfg
    with httpx.Client(timeout=20, trust_env=False) as client:
        res = client.post(
            f"{settings.pleiades_api_url.rstrip('/')}/node/console-key",
            headers={"Authorization": f"Bearer {settings.node_token}"},
            json={"node_id": node_id, "node_name": settings.node_name, "regenerate": regenerate},
        )
        res.raise_for_status()
    data = res.json()
    if data.get("api_key"):
        cfg.update({
            "node_console_application_id": data["application_id"],
            "node_console_api_key": data["api_key"],
            "node_console_api_key_prefix": data["key_prefix"],
        })
        save_local_config(cfg)
    return cfg | data


def console_models(settings: NodeSettings) -> list[dict]:
    cfg = load_local_config()
    with httpx.Client(timeout=20, trust_env=False) as client:
        res = client.get(f"{settings.pleiades_api_url.rstrip('/')}/models", headers={"Authorization": f"Bearer {cfg['node_console_api_key']}"})
        res.raise_for_status()
    return res.json().get("data", [])


def console_chat(settings: NodeSettings, model: str, prompt: str) -> dict:
    cfg = load_local_config()
    with httpx.Client(timeout=120, trust_env=False) as client:
        res = client.post(
            f"{settings.pleiades_api_url.rstrip('/')}/chat",
            headers={"Authorization": f"Bearer {cfg['node_console_api_key']}"},
            json={"model": model, "prompt": prompt, "session_id": "node-console-session"},
        )
        res.raise_for_status()
    return res.json()
