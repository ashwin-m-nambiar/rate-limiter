import pytest
from unittest.mock import AsyncMock, patch
from app.services.sliding_window import SlidingWindowService
from app.config.settings import get_settings

settings = get_settings()

@pytest.mark.asyncio
async def test_allowed_when_under_limit(mock_redis):
    mock_redis.eval = AsyncMock(return_value=[1, 50.0])
    svc = SlidingWindowService(mock_redis)
    result = await svc.check("test-client", "/api/orders")
    assert result["allowed"] is True
    assert result["count"] == 50.0

@pytest.mark.asyncio
async def test_denied_when_over_limit(mock_redis):
    mock_redis.eval = AsyncMock(return_value=[0, 1001.0])
    svc = SlidingWindowService(mock_redis)
    result = await svc.check("test-client", "/api/orders")
    assert result["allowed"] is False
    assert result["remaining"] == 0

@pytest.mark.asyncio
async def test_anomaly_flag_at_threshold(mock_redis):
    # 80% of 1000 default limit = 800
    mock_redis.eval = AsyncMock(return_value=[1, 850.0])
    svc = SlidingWindowService(mock_redis)
    result = await svc.check("test-client", "/api/orders")
    assert result["is_anomalous"] is True

@pytest.mark.asyncio
async def test_not_anomalous_below_threshold(mock_redis):
    mock_redis.eval = AsyncMock(return_value=[1, 200.0])
    svc = SlidingWindowService(mock_redis)
    result = await svc.check("test-client", "/api/orders")
    assert result["is_anomalous"] is False

@pytest.mark.asyncio
async def test_redis_failure_fails_open(mock_redis):
    mock_redis.eval = AsyncMock(side_effect=Exception("Connection refused"))
    svc = SlidingWindowService(mock_redis)
    result = await svc.check("test-client", "/api/orders")
    # Fail open — don't block traffic when Redis is down
    assert result["allowed"] is True

@pytest.mark.asyncio
async def test_premium_client_gets_higher_limit(mock_redis):
    from app.services.sliding_window import get_limit_for
    assert get_limit_for("premium-client", "/api/orders") == 5000

@pytest.mark.asyncio
async def test_free_client_gets_lower_limit(mock_redis):
    from app.services.sliding_window import get_limit_for
    assert get_limit_for("free-client", "/api/orders") == 100