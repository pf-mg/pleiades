import pytest
from fastapi import HTTPException
from server.legacy.rate_limit import InMemoryRateLimiter


def test_rate_limit_window_blocks():
    limiter = InMemoryRateLimiter()
    limiter.check("app", 1)
    with pytest.raises(HTTPException) as exc:
        limiter.check("app", 1)
    assert exc.value.status_code == 429
    assert exc.value.detail["error"] == "rate_limit_exceeded"
