import logging
from app.config.settings import get_settings
from app.redis_client.lua_executor import LuaExecutor
import redis.asyncio as aioredis

logger = logging.getLogger(__name__)
settings = get_settings()

# Per-client per-endpoint rule overrides (loaded from config)
RULES: dict[str, dict[str, int]] = {
    "premium-client": {"/api/orders": 5000, "/api/search": 2000},
    "free-client": {"/api/orders": 100},
}

def get_limit_for(client_id: str, endpoint: str) -> int:
    client_rules = RULES.get(client_id, {})
    return client_rules.get(endpoint, settings.default_limit)

class SlidingWindowService:
    def __init__(self, r: aioredis.Redis):
        self.executor = LuaExecutor(r)

    async def check(self, client_id: str, endpoint: str) -> dict:
        limit = get_limit_for(client_id, endpoint)
        window_seconds = settings.default_window_seconds

        allowed, weighted_count = await self.executor.execute(
            client_id=client_id,
            endpoint=endpoint,
            limit=limit,
            window_seconds=window_seconds,
        )

        threshold = limit * (settings.anomaly_threshold_pct / 100)
        is_anomalous = weighted_count >= threshold

        return {
            "allowed": allowed,
            "count": weighted_count,
            "limit": limit,
            "remaining": max(0, int(limit - weighted_count)),
            "window_seconds": window_seconds,
            "is_anomalous": is_anomalous,
        }