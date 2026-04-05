import asyncio
import json
import logging
from typing import Optional
from groq import AsyncGroq
from app.config.settings import get_settings

logger = logging.getLogger(__name__)
settings = get_settings()

_groq_client: Optional[AsyncGroq] = None

def get_groq_client() -> AsyncGroq:
    global _groq_client
    if _groq_client is None:
        _groq_client = AsyncGroq(api_key=settings.groq_api_key)
    return _groq_client

SYSTEM_PROMPT = """\
You are a network abuse detection classifier for an API rate limiter.
Analyze the provided request metadata and classify the traffic pattern.

Classification categories:
NORMAL     - Legitimate user behavior, variable timing, diverse endpoints
SUSPICIOUS - Possibly automated, uniform timing or repetitive endpoints
BOT        - Clearly automated: uniform timing (<5ms variance), single endpoint hammering, or user-agent anomalies
ATTACK     - Coordinated abuse: multiple IPs, credential stuffing patterns, or extreme velocity

Respond ONLY with valid JSON and nothing else:
{
  "classification": "NORMAL|SUSPICIOUS|BOT|ATTACK",
  "confidence": 0.0-1.0,
  "reasoning": "one sentence explanation",
  "recommendedAction": "ALLOW|THROTTLE_50PCT|BLOCK_1H|BLOCK_24H"
}"""

ACTION_TO_DURATION: dict[str, Optional[int]] = {
    "ALLOW": None,
    "THROTTLE_50PCT": None,
    "BLOCK_1H": 3600,
    "BLOCK_24H": 86400,
}

async def classify(client_id: str, metadata: dict) -> dict:
    if not settings.classifier_enabled:
        return {"classification": "NORMAL", "confidence": 1.0,
                "reasoning": "Classifier disabled", "recommendedAction": "ALLOW"}

    client = get_groq_client()
    try:
        response = await asyncio.wait_for(
            client.chat.completions.create(
                model=settings.groq_model,
                messages=[
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": json.dumps(metadata)},
                ],
                max_tokens=settings.groq_max_tokens,
                temperature=0.0,  # Deterministic output
            ),
            timeout=settings.classifier_timeout_seconds,
        )

        raw = response.choices[0].message.content.strip()
        # Strip markdown code fences if present
        if raw.startswith("```"):
            raw = raw.split("```")[1]
            if raw.startswith("json"):
                raw = raw[4:]
        verdict = json.loads(raw.strip())
        logger.info(f"Classifier verdict for {client_id}: {verdict['classification']} ({verdict['confidence']:.2f})")
        return verdict

    except asyncio.TimeoutError:
        logger.warning(f"Classifier timed out for {client_id} — failing open")
        return {"classification": "NORMAL", "confidence": 0.0,
                "reasoning": "Timeout — failed open", "recommendedAction": "ALLOW"}
    except Exception as e:
        logger.error(f"Classifier error for {client_id}: {e}")
        return {"classification": "NORMAL", "confidence": 0.0,
                "reasoning": f"Error: {str(e)}", "recommendedAction": "ALLOW"}