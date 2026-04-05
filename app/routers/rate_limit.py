import logging
from fastapi import APIRouter, Request, HTTPException
from fastapi.responses import JSONResponse
from app.models.request import RateLimitRequest
from app.models.decision import RateLimitDecision
from app.services.rate_limiter import check_rate_limit

logger = logging.getLogger(__name__)
router = APIRouter(tags=["rate-limiting"])

@router.post(
    "/check",
    response_model=RateLimitDecision,
    summary="Check if a request is within rate limits",
    responses={
        200: {"description": "Request allowed"},
        429: {"description": "Rate limit exceeded"},
    },
)
async def check(req: RateLimitRequest, request: Request):
    try:
        decision = await check_rate_limit(request.app.state.redis, req)
    except Exception as e:
        logger.error(f"Unexpected error in rate limit check: {e}")
        # Fail open — never let the rate limiter become a single point of failure
        raise HTTPException(status_code=500, detail="Rate limiter internal error")

    status_code = 200 if decision.allowed else 429
    headers = {
        "X-RateLimit-Limit": str(decision.limit),
        "X-RateLimit-Remaining": str(decision.remaining),
        "X-RateLimit-Status": decision.status.value,
    }
    if decision.retry_after_seconds:
        headers["Retry-After"] = str(decision.retry_after_seconds)

    return JSONResponse(
        content=decision.model_dump(),
        status_code=status_code,
        headers=headers,
    )

@router.get("/health", summary="Health check")
async def health(request: Request):
    try:
        await request.app.state.redis.ping()
        redis_ok = True
    except Exception:
        redis_ok = False

    return {"status": "ok" if redis_ok else "degraded", "redis": redis_ok}