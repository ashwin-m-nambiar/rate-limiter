import asyncio
import logging
from typing import Optional
import redis.asyncio as aioredis

logger = logging.getLogger(__name__)

# In-memory layer (fast O(1) lookup before Redis round-trip)
_local_blocklist: dict[str, int] = {}

class BlocklistCache:
    async def is_blocked(self, r: aioredis.Redis, client_id: str) -> bool:
        # Check local cache first
        if client_id in _local_blocklist:
            return True

        # Fall back to Redis
        try:
            result = await r.get(f"blocklist:{client_id}")
            if result:
                _local_blocklist[client_id] = 1
                return True
        except Exception as e:
            logger.warning(f"Blocklist Redis check failed for {client_id}: {e}")

        return False

    async def block(
        self,
        r: aioredis.Redis,
        client_id: str,
        duration_seconds: int,
        reason: str = "UNKNOWN",
    ) -> None:
        try:
            await r.setex(f"blocklist:{client_id}", duration_seconds, reason)
            _local_blocklist[client_id] = 1
            logger.info(f"Blocked {client_id} for {duration_seconds}s — reason: {reason}")
        except Exception as e:
            logger.error(f"Failed to write block for {client_id}: {e}")

    async def unblock(self, r: aioredis.Redis, client_id: str) -> None:
        try:
            await r.delete(f"blocklist:{client_id}")
            _local_blocklist.pop(client_id, None)
            logger.info(f"Unblocked {client_id}")
        except Exception as e:
            logger.error(f"Failed to unblock {client_id}: {e}")

    async def get_block_reason(self, r: aioredis.Redis, client_id: str) -> Optional[str]:
        try:
            result = await r.get(f"blocklist:{client_id}")
            return result.decode() if result else None
        except Exception:
            return None