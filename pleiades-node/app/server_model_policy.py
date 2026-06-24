import httpx
from .config import NodeSettings


def fetch_server_allowed_models(settings: NodeSettings) -> dict:
    try:
        with httpx.Client(timeout=10, trust_env=False) as client:
            res = client.get(
                f"{settings.pleiades_api_url.rstrip('/')}/node/server-model-policy",
                headers={"Authorization": f"Bearer {settings.node_token}"},
            )
            res.raise_for_status()
        return {"server_policy_available": True, "allowed_models": res.json().get("allowed_models", [])}
    except Exception:
        return {"server_policy_available": False, "allowed_models": []}
