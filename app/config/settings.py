from pydantic_settings import BaseSettings
from pydantic import Field
from typing import List, Optional
from functools import lru_cache

class ClientRule(BaseSettings):
    client_id: str
    endpoint: str
    limit: int

class Settings(BaseSettings):
    # App
    app_name: str = "rate-limiter-service"
    debug: bool = False

    # Redis
    redis_host: str = "localhost"
    redis_port: int = 6379
    redis_password: Optional[str] = None
    redis_db: int = 0

    # Rate limiting defaults
    default_limit: int = 1000
    default_window_seconds: int = 60
    anomaly_threshold_pct: int = 80

    # Groq (free LLM)
    groq_api_key: str
    groq_model: str = "llama-3.1-8b-instant"
    groq_max_tokens: int = 200

    # AI classifier settings
    classifier_enabled: bool = True
    classifier_timeout_seconds: float = 10.0

    class Config:
        env_file = ".env"
        env_file_encoding = "utf-8"

@lru_cache()
def get_settings() -> Settings:
    return Settings()