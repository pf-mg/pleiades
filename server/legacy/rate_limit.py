import time
from collections import defaultdict, deque
from fastapi import HTTPException


class InMemoryRateLimiter:
    def __init__(self):
        self._hits = defaultdict(deque)

    def check(self, application_id: str, requests_per_minute: int) -> None:
        now = time.time()
        bucket = self._hits[application_id]
        while bucket and now - bucket[0] > 60:
            bucket.popleft()
        if len(bucket) >= requests_per_minute:
            raise HTTPException(status_code=429, detail={"error": "rate_limit_exceeded"})
        bucket.append(now)


rate_limiter = InMemoryRateLimiter()
