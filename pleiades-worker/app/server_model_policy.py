import logging
import httpx
from .config import WorkerSettings

logger = logging.getLogger(__name__)


def fetch_server_allowed_models(settings: WorkerSettings) -> dict:
    base = settings.pleiades_api_url.rstrip("/")
    headers = {"Authorization": f"Bearer {settings.worker_token}"}
    try:
        with httpx.Client(timeout=10, trust_env=False) as client:
            res = client.get(f"{base}/worker/server-model-policy", headers=headers)
            if res.status_code == 404:
                logger.warning("Server has no /worker/server-model-policy (older Server); using /node/server-model-policy")
                res = client.get(f"{base}/node/server-model-policy", headers=headers)
            res.raise_for_status()
        return {"server_policy_available": True, "allowed_models": res.json().get("allowed_models", [])}
    except Exception:
        return {"server_policy_available": False, "allowed_models": []}
