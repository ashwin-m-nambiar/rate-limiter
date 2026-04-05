import pytest
from unittest.mock import AsyncMock, patch
from app.models.request import RateLimitRequest
from app.services.rate_limiter import check_rate_limit
from app.models.decision import DecisionStatus

def make_request(**kwargs):
    defaults = {"client_id": "test-client", "endpoint": "/api/orders", "method": "POST"}
    return RateLimitRequest(**{**defaults, **kwargs})

@pytest.mark.asyncio
async def test_blocked_client_returns_blocked(mock_redis):
    with patch("app.services.rate_limiter.blocklist") as bl:
        bl.is_blocked = AsyncMock(return_value=True)
        bl.get_block_reason = AsyncMock(return_value="BOT")
        result = await check_rate_limit(mock_redis, make_request())
    assert result.status == DecisionStatus.BLOCKED
    assert result.allowed is False

@pytest.mark.asyncio
async def test_allowed_request_returns_allowed(mock_redis):
    with patch("app.services.rate_limiter.blocklist") as bl:
        bl.is_blocked = AsyncMock(return_value=False)
        with patch("app.services.rate_limiter.SlidingWindowService") as SWS:
            sws_instance = AsyncMock()
            sws_instance.check = AsyncMock(return_value={
                "allowed": True, "count": 10.0, "limit": 1000,
                "remaining": 990, "window_seconds": 60, "is_anomalous": False,
            })
            SWS.return_value = sws_instance
            result = await check_rate_limit(mock_redis, make_request())
    assert result.status == DecisionStatus.ALLOWED
    assert result.allowed is True
    assert result.remaining == 990

@pytest.mark.asyncio
async def test_denied_request_includes_retry_after(mock_redis):
    with patch("app.services.rate_limiter.blocklist") as bl:
        bl.is_blocked = AsyncMock(return_value=False)
        with patch("app.services.rate_limiter.SlidingWindowService") as SWS:
            sws_instance = AsyncMock()
            sws_instance.check = AsyncMock(return_value={
                "allowed": False, "count": 1001.0, "limit": 1000,
                "remaining": 0, "window_seconds": 60, "is_anomalous": True,
            })
            SWS.return_value = sws_instance
            result = await check_rate_limit(mock_redis, make_request())
    assert result.status == DecisionStatus.DENIED
    assert result.retry_after_seconds == 60