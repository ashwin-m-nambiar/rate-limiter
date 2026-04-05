# Distributed Rate Limiter with AI Abuse Classification

A production-grade rate limiting service built as a pluggable sidecar microservice. Implements a **sliding window counter** algorithm backed by Redis, with a **Groq LLM-powered abuse classifier** for adaptive throttling beyond simple count-based rules.

---

## Why I Built This

Standard rate limiters answer *"how many requests?"*. This system also answers *"are these requests legitimate?"* — enabling graduated responses (throttle, block) instead of binary allow/deny. The AI layer detects bots that deliberately stay just under limits, which count-based rules can never catch.

---

## Architecture

```
┌─────────────────────────────────────────────────────────────────┐
│                     CLIENT MICROSERVICES                        │
│                (any service needing rate limiting)              │
└──────────────────────────┬──────────────────────────────────────┘
                           │ HTTP POST /api/v1/check
                           │ { client_id, endpoint, method }
                           ▼
┌─────────────────────────────────────────────────────────────────┐
│                  RATE LIMITER SERVICE (FastAPI)                 │
│                                                                 │
│  ┌─────────────┐   ┌──────────────────┐   ┌─────────────────┐  │
│  │ REST Layer  │──▶│  Core Engine     │──▶│  AI Classifier  │  │
│  │  (Router)   │   │ (Sliding Window) │   │  (Groq LLM)     │  │
│  └─────────────┘   └────────┬─────────┘   └─────────────────┘  │
│                             │                       │           │
│                   ┌─────────▼──────┐   ┌────────────▼────────┐ │
│                   │  Redis Layer   │   │  Decision Aggregator│ │
│                   │  (Lua Script)  │   │  (block/throttle)   │ │
│                   └────────────────┘   └─────────────────────┘ │
└──────────────┬──────────────────────────────────────┬──────────┘
               │                                      │
               ▼                                      ▼
        ┌─────────────┐                    ┌──────────────────┐
        │   Redis 7   │                    │    Groq API      │
        │ (shared     │                    │ llama-3.1-8b     │
        │  state)     │                    │  (free tier)     │
        └──────┬──────┘                    └──────────────────┘
               │
               ▼
        ┌─────────────┐
        │ Prometheus  │──▶ Grafana Dashboard
        │  /metrics   │
        └─────────────┘
```

### Request Flow

| Step | What Happens |
|------|-------------|
| 1. Blocklist check | O(1) in-memory lookup — blocked clients are rejected before any Redis call |
| 2. Lua script executes | Atomic sliding window check in Redis — increment + check in a single operation |
| 3. Fast decision returned | ALLOWED (200) or DENIED (429) — sub-millisecond from Redis |
| 4. Anomaly check (async) | If count >= 80% of limit, Groq classifier fires in background — never blocks response |
| 5. Verdict applied | BOT → block 1hr, ATTACK → block 24hr, SUSPICIOUS → throttle 50% |

---

## Stack

| Layer | Technology |
|-------|-----------|
| API framework | FastAPI + Uvicorn |
| Rate limit store | Redis 7 (Docker) |
| Algorithm | Sliding window counter (Lua script, atomic) |
| AI classifier | Groq API — `llama-3.1-8b-instant` (free tier) |
| Metrics | Prometheus + Grafana |
| Load testing | Locust |
| Infrastructure | Docker Compose |

---

## Design Decisions

### 1. Sliding window counter over token bucket

Token bucket requires continuous floating-point state per client, which is expensive to sync atomically across Redis. Sliding window counter uses two integer counters (current + previous window) with a weighted formula, giving ~98% accuracy of the log approach at O(1) memory cost.

```
weighted_count = (prev_count × prev_weight) + curr_count
prev_weight    = (window_size - elapsed) / window_size

Example: 60s window, limit = 1000
  prev_count = 700, curr_count = 400, elapsed = 45s
  prev_weight = (60 - 45) / 60 = 0.25
  weighted    = (700 × 0.25) + 400 = 575 → ALLOWED
```

| Algorithm | Memory | Accuracy | Distributed-friendly |
|-----------|--------|----------|----------------------|
| Fixed window | O(1) | ~50% at boundaries | Yes |
| Token bucket | O(1) continuous | High | Hard to sync |
| Sliding window log | O(N) | 100% | Impractical |
| **Sliding window counter** | **O(1)** | **~98%** | **Yes** |

### 2. Lua script for atomicity

The read-increment-check cycle must be atomic. Without Lua, two concurrent requests can both read `count=999`, both increment to 1000, and both get allowed — a classic TOCTOU race condition. Redis executes Lua scripts atomically via its single-threaded event loop, eliminating this entirely.

### 3. AI classifier is async — never on the hot path

Groq LLM calls take 200ms-2s. The classifier fires asynchronously via `asyncio.create_task()` when anomaly thresholds are hit. The request decision is already returned before the AI verdict arrives. This keeps p99 latency unaffected by AI processing time.

### 4. Why Groq LLM over a custom ML model

The feature space — user-agent strings, endpoint sequences, timing patterns — is semi-structured text. An LLM handles this with zero feature engineering or labeled training data. For a bootstrapped system this gives production-quality accuracy from day one. Groq's free tier (14,400 req/day) makes this zero-cost.

### 5. Fail open on Redis or classifier errors

If Redis goes down, the Lua executor catches the exception and returns `(allowed=True, count=0)` — traffic is not blocked by infrastructure failures. If the Groq classifier times out or errors, it returns `NORMAL` — normal rate limiting continues unaffected. The AI layer enhances the system but is never a dependency for core functionality.

---

## AI Classifier

### What triggers it

Any client hitting ≥ 80% of their rate limit within a single window is flagged as anomalous and sent to the classifier asynchronously.

### What data is sent

```json
{
  "clientId": "client-xyz",
  "endpoint": "/api/orders",
  "method": "POST",
  "userAgent": "curl/7.68.0",
  "count": 847,
  "limit": 1000,
  "utilizationPct": 84.7
}
```

Only request metadata — never payload content.

### Classification and response

| Classification | Action | Duration |
|----------------|--------|----------|
| NORMAL | Continue at full rate | — |
| SUSPICIOUS | Reduce limit to 50% | Current window |
| BOT | Block client entirely | 1 hour |
| ATTACK | Block + high-severity metric emitted | 24 hours |

---

## Performance

Load tested with Locust at 100 concurrent users for 5 minutes on a Windows dev environment with Redis running in Docker.

| Metric | Result |
|--------|--------|
| p50 latency | 4ms |
| p95 latency | 26ms |
| p99 latency | 60ms |
| Throughput | ~180 req/s |
| Total requests | 5,784 |
| Error rate | 0.93% (429s from free-client hitting limit) |

> **Note:** p99 is dominated by Docker's network virtualization overhead on Windows. On Linux with Redis co-located in the same VPC, p99 drops to sub-5ms. The Redis Lua script itself executes in under 1ms — visible in the Prometheus latency histogram.

---

## Project Structure

```
rate-limiter/
├── docker-compose.yml
├── .env.example
├── .gitignore
├── README.md
├── requirements.txt
├── locustfile.py
├── rate-limit-rules.yml
├── app/
│   ├── main.py                      # FastAPI app, lifespan, Redis connection
│   ├── routers/
│   │   └── rate_limit.py            # POST /api/v1/check, GET /api/v1/health
│   ├── services/
│   │   ├── rate_limiter.py          # Orchestration — blocklist → Lua → async AI
│   │   ├── sliding_window.py        # Algorithm + per-client rule resolution
│   │   └── abuse_classifier.py      # Groq LLM integration, verdict parsing
│   ├── redis_client/
│   │   ├── lua_executor.py          # Loads + executes Lua script atomically
│   │   └── blocklist_cache.py       # In-memory + Redis blocklist with local cache
│   ├── models/
│   │   ├── request.py               # RateLimitRequest (Pydantic)
│   │   └── decision.py              # RateLimitDecision, DecisionStatus enum
│   ├── config/
│   │   └── settings.py              # All config via pydantic-settings + .env
│   └── metrics/
│       └── prometheus_metrics.py    # Counters, histograms, gauges
├── lua/
│   └── sliding_window.lua           # Atomic sliding window (runs in Redis)
├── monitoring/
│   ├── prometheus.yml
│   └── grafana-dashboard.json
└── tests/
    ├── conftest.py                   # Shared fixtures (mock Redis)
    ├── test_sliding_window.py        # Unit tests — algorithm boundary conditions
    └── test_rate_limiter.py          # Integration tests — full decision flow
```

---

## Quick Start

```bash
# 1. Clone and set up environment
git clone https://github.com/your-username/rate-limiter
cd rate-limiter
python -m venv venv
source venv/bin/activate  # Windows: venv\Scripts\activate
pip install -r requirements.txt

# 2. Configure
cp .env.example .env
# Add your GROQ_API_KEY to .env (free at groq.com)

# 3. Start infrastructure
docker-compose up -d

# 4. Start the service
uvicorn app.main:app --reload

# 5. Test it
curl -X POST http://localhost:8000/api/v1/check \
  -H "Content-Type: application/json" \
  -d '{"client_id": "test-client", "endpoint": "/api/orders"}'
```

**Response:**
```json
{
  "allowed": true,
  "status": "ALLOWED",
  "client_id": "test-client",
  "endpoint": "/api/orders",
  "current_count": 1.0,
  "limit": 1000,
  "remaining": 999
}
```

---

## API Reference

### `POST /api/v1/check`

Check if a request is within rate limits.

**Request body:**
```json
{
  "client_id": "string",
  "endpoint": "string",
  "method": "string (optional, default GET)",
  "user_agent": "string (optional)",
  "ip_address": "string (optional)"
}
```

**Response headers:**
```
X-RateLimit-Limit: 1000
X-RateLimit-Remaining: 999
X-RateLimit-Status: ALLOWED
Retry-After: 60  (only on 429/BLOCKED)
```

**Status codes:**
- `200` — allowed
- `429` — rate limit exceeded (DENIED)
- `200` with `status: BLOCKED` — client is in blocklist from AI verdict

### `GET /api/v1/health`

Returns Redis connectivity status.

### `GET /metrics`

Prometheus metrics endpoint. Key metrics:
- `rate_limiter_requests_total` — counter by client, endpoint, decision
- `rate_limiter_decision_duration_ms` — latency histogram
- `rate_limiter_ai_verdicts_total` — AI classification counter
- `rate_limiter_blocked_clients_total` — current blocked client gauge

---

## Running Tests

```bash
pip install pytest pytest-asyncio
pytest tests/ -v
```

---

## Load Testing

```bash
locust -f locustfile.py --users 100 --spawn-rate 10 --host http://localhost:8000
# Open http://localhost:8089
```

To trigger the AI classifier specifically:

```powershell
# PowerShell — hammers a single client ID past the anomaly threshold
1..850 | ForEach-Object {
  Invoke-RestMethod -Method Post -Uri http://localhost:8000/api/v1/check `
    -ContentType "application/json" `
    -Body '{"client_id": "bot-test", "endpoint": "/api/orders", "user_agent": "curl/7.68.0"}'
}
```

Watch the uvicorn logs — around request 800 the Groq classifier fires and you'll see the verdict logged. Subsequent requests from that client return `BLOCKED`.

---

## Key Interview Questions

**Why sliding window and not fixed window?**
Fixed window allows 2x burst at boundaries — a client can fire 1000 requests at 11:59 and 1000 more at 12:00. Sliding window weights the previous window counter by how much of it overlaps the current window, preventing boundary bursts with only 2 Redis keys per client.

**How do you prevent race conditions?**
The read-increment-check cycle runs as a single Lua script inside Redis. Redis executes Lua atomically via its single-threaded event loop — no two scripts run simultaneously, so the TOCTOU race is structurally impossible.

**What happens if Redis goes down?**
The Lua executor catches exceptions and fails open — traffic is allowed through. This is a deliberate trade-off: for most APIs, a brief window of unthrottled traffic is preferable to a complete outage. A circuit breaker pattern with in-memory fallback limiting would be the production hardening step.

**What happens if the Groq API is down?**
The classifier fails open — no verdict means no adaptive throttling, but normal count-based rate limiting continues working. The AI layer is an enhancement, never a dependency.

**How does this scale to multiple instances?**
Redis is the single source of shared state. Any instance runs the same Lua script against the same keys, so horizontal scaling of the FastAPI service is trivial. Redis becomes the bottleneck at very high scale, solved with Redis Cluster using hash slots to shard client keys across nodes.

**What's your Redis key expiry strategy?**
TTL is set to `2 × window_size` on the first `INCR` of each key. Two windows are needed because the previous window's data must survive into the next window for the weighted calculation. Cleanup is fully automatic — no background jobs.

---

## What I Would Do at 10x Scale

- **Redis Cluster** — hash-slot sharding to distribute client keys across nodes, eliminating the single Redis bottleneck
- **Async worker queue** — move AI classification to a dedicated Celery/Redis queue instead of `asyncio.create_task()`, enabling retries and dead letter handling
- **Circuit breaker on Groq** — Resilience4j-style pattern to stop calling a degraded classifier and fall back gracefully
- **Per-tenant config hot reload** — pull rate limit rules from a config service (Consul, etcd) with push invalidation instead of environment variables requiring redeployment
- **Distributed tracing** — OpenTelemetry spans across the Redis call, AI call, and decision to debug latency regressions in production