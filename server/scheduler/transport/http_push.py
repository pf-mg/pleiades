import time
import httpx
from server.scheduler.transport.base import DispatchResult
from server.legacy.models_orm import Job, Worker
from server.privacy.sanitizer import sanitize_error


class HttpPushTransport:
    async def dispatch(self, worker: Worker, job: Job, payload: dict, timeout_seconds: int) -> DispatchResult:
        started = time.time()
        try:
            async with httpx.AsyncClient(timeout=timeout_seconds, trust_env=False) as client:
                res = await client.post(
                    f"{worker.local_api_url.rstrip('/')}/local/execute",
                    headers={"Authorization": f"Bearer {worker.local_api_shared_secret}"},
                    json={"job_id": job.job_id, "model": job.model, "timeout_seconds": timeout_seconds, **payload},
                )
            duration = int((time.time() - started) * 1000)
            if res.status_code >= 500:
                return DispatchResult(False, "failed", error_type="runtime_unavailable", duration_ms=duration)
            data = res.json()
            if not data.get("ok", True):
                return DispatchResult(False, "failed", error_type=data.get("error_type", "worker_error"), raw_response=data, duration_ms=duration)
            return DispatchResult(True, "success", response_text=data.get("response", ""), raw_response=data, duration_ms=duration)
        except httpx.TimeoutException:
            return DispatchResult(False, "timed_out", error_type="dispatch_timeout")
        except Exception as exc:
            return DispatchResult(False, "failed", error_type=sanitize_error(exc))

    async def health(self, worker: Worker) -> bool:
        try:
            async with httpx.AsyncClient(timeout=3, trust_env=False) as client:
                res = await client.get(f"{worker.local_api_url.rstrip('/')}/health")
            return res.status_code == 200
        except Exception:
            return False
