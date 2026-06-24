import asyncio
import httpx
from .config import NodeSettings


async def heartbeat_loop(settings: NodeSettings, node_id: str, local_models: list[str], shared: list[str], security: dict):
    while True:
        async with httpx.AsyncClient(timeout=10, trust_env=False) as client:
            try:
                await client.post(
                    f"{settings.pleiades_api_url.rstrip('/')}/heartbeat",
                    headers={"Authorization": f"Bearer {settings.node_token}"},
                    json={
                        "node_id": node_id,
                        "local_api_url": settings.advertised_local_api_url,
                        "local_models": local_models,
                        "locally_shared_models": shared,
                        "ollama_security": security,
                    },
                )
            except Exception:
                pass
        await asyncio.sleep(15)
