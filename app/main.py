import logging
import redis.asyncio as aioredis
from fastapi import FastAPI
from contextlib import asynccontextmanager
from prometheus_fastapi_instrumentator import Instrumentator
from app.routers import rate_limit
from app.config.settings import get_settings

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s %(levelname)s %(name)s — %(message)s",
)
logger = logging.getLogger(__name__)
settings = get_settings()

@asynccontextmanager
async def lifespan(app: FastAPI):
    # Startup
    logger.info("Connecting to Redis...")
    app.state.redis = aioredis.Redis(
        host=settings.redis_host,
        port=settings.redis_port,
        password=settings.redis_password,
        db=settings.redis_db,
        decode_responses=True,
        socket_connect_timeout=5,
    )
    try:
        await app.state.redis.ping()
        logger.info("Redis connected successfully")
    except Exception as e:
        logger.error(f"Redis connection failed: {e}")

    yield

    # Shutdown
    logger.info("Closing Redis connection...")
    await app.state.redis.aclose()

app = FastAPI(
    title="Distributed Rate Limiter",
    description="Sliding window rate limiter with AI-powered abuse classification",
    version="1.0.0",
    lifespan=lifespan,
)

# Prometheus metrics endpoint at /metrics
Instrumentator().instrument(app).expose(app)

app.include_router(rate_limit.router, prefix="/api/v1")