import time
import logging
from pathlib import Path
import redis.asyncio as aioredis
from app.config.settings import get_settings

logger = logging.getLogger(__name__)
settings = get_settings()

LUA_SCRIPT_PATH = Path(__file__).parent.parent.parent / "lua" / "sliding_window.lua"

class LuaExecutor:
    def __init__(self, r: aioredis.Redis):
        self.r = r
        self._script: str = LUA_SCRIPT_PATH.read_text()

    async def execute(
        self,
        client_id: str,
        endpoint: str,
        limit: int,
        window_seconds: int,
    ) -> tuple[bool, float]:
        window_ms = window_seconds * 1000
        now_ms = int(time.time() * 1000)
        bucket = now_ms // window_ms

        key_current = f"ratelimit:{client_id}:{endpoint}:{bucket}"
        key_previous = f"ratelimit:{client_id}:{endpoint}:{bucket - 1}"

        try:
            result = await self.r.eval(
                self._script,
                2,
                key_current,
                key_previous,
                limit,
                window_ms,
                now_ms,
            )
            allowed = bool(result[0])
            weighted_count = float(result[1])
            return allowed, weighted_count

        except Exception as e:
            logger.error(f"Redis Lua execution failed: {e}")
            # Fail open — do not block traffic when Redis has issues
            return True, 0.0