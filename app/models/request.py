from pydantic import BaseModel, Field
from typing import Optional

class RateLimitRequest(BaseModel):
    client_id: str = Field(..., description="Unique identifier for the client")
    endpoint: str = Field(..., description="The API endpoint being accessed")
    method: Optional[str] = Field(default="GET", description="HTTP method")
    user_agent: Optional[str] = Field(default=None)
    ip_address: Optional[str] = Field(default=None)