from pydantic import BaseModel
from enum import Enum
from typing import Optional

class DecisionStatus(str, Enum):
    ALLOWED = "ALLOWED"
    DENIED = "DENIED"
    BLOCKED = "BLOCKED"

class RateLimitDecision(BaseModel):
    allowed: bool
    status: DecisionStatus
    client_id: str
    endpoint: str
    current_count: float
    limit: int
    remaining: int
    reason: Optional[str] = None
    retry_after_seconds: Optional[int] = None