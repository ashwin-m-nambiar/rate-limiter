import asyncio
import logging
from app.redis_client.blocklist_cache import BlocklistCache
from app.services.sliding_window import SlidingWindowService
from app.services.abuse_classifier import classify, ACTION_TO_DURATION
from app.metrics.prometheus_metrics import (
    record_decision, record_ai_verdict, record_latency
)
from app.models.request import RateLimitRequest
from app.models.decision import RateLimitDecision, DecisionStatus
import redis.asyncio as aioredis
import time

logger = logging.getLogger(__name__)
blocklist = BlocklistCache()

async def check_rate_limit(r: aioredis.Redis, req: RateLimitRequest) -> RateLimitDecision:
    start = time.perf_counter()

    # Step 1: Blocklist check (in-memory + Redis, O(1))
    if await blocklist.is_blocked(r, req.client_id):
        reason = await blocklist.get_block_reason(r, req.client_id)
        record_decision(req.client_id, req.endpoint, "blocked")
        return RateLimitDecision(
            allowed=False,
            status=DecisionStatus.BLOCKED,
            client_id=req.client_id,
            endpoint=req.endpoint,
            current_count=0,
            limit=0,
            remaining=0,
            reason=reason or "BLOCKED",
            retry_after_seconds=3600,
        )

    # Step 2: Sliding window check (atomic Lua in Redis)
    sw = SlidingWindowService(r)
    result = await sw.check(req.client_id, req.endpoint)

    # Step 3: Fire AI classifier asynchronously if near threshold — never blocks response
    if result["is_anomalous"]:
        metadata = {
            "clientId": req.client_id,
            "endpoint": req.endpoint,
            "method": req.method,
            "userAgent": req.user_agent,
            "ipAddress": req.ip_address,
            "count": result["count"],
            "limit": result["limit"],
            "utilizationPct": round((result["count"] / result["limit"]) * 100, 1),
        }
        asyncio.create_task(_apply_verdict(r, req.client_id, metadata))

    # Step 4: Return fast decision
    latency_ms = (time.perf_counter() - start) * 1000
    record_latency(latency_ms)

    if result["allowed"]:
        record_decision(req.client_id, req.endpoint, "allowed")
        return RateLimitDecision(
            allowed=True,
            status=DecisionStatus.ALLOWED,
            client_id=req.client_id,
            endpoint=req.endpoint,
            current_count=result["count"],
            limit=result["limit"],
            remaining=result["remaining"],
        )
    else:
        record_decision(req.client_id, req.endpoint, "denied")
        return RateLimitDecision(
            allowed=False,
            status=DecisionStatus.DENIED,
            client_id=req.client_id,
            endpoint=req.endpoint,
            current_count=result["count"],
            limit=result["limit"],
            remaining=0,
            reason="Rate limit exceeded",
            retry_after_seconds=result["window_seconds"],
        )

async def _apply_verdict(r: aioredis.Redis, client_id: str, metadata: dict) -> None:
    verdict = await classify(client_id, metadata)
    action = verdict.get("recommendedAction", "ALLOW")
    record_ai_verdict(client_id, verdict.get("classification", "UNKNOWN"))

    duration = ACTION_TO_DURATION.get(action)
    if duration:
        await blocklist.block(r, client_id, duration, reason=verdict.get("classification", "BLOCKED"))