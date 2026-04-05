from prometheus_client import Counter, Histogram, Gauge

request_counter = Counter(
    "rate_limiter_requests_total",
    "Total rate limit checks",
    ["client_id", "endpoint", "decision"],
)

latency_histogram = Histogram(
    "rate_limiter_decision_duration_ms",
    "Latency of rate limit decisions in milliseconds",
    buckets=[0.5, 1, 2, 5, 10, 25, 50, 100],
)

ai_verdict_counter = Counter(
    "rate_limiter_ai_verdicts_total",
    "AI classifier verdicts",
    ["client_id", "classification"],
)

blocked_clients_gauge = Gauge(
    "rate_limiter_blocked_clients_total",
    "Number of currently blocked clients",
)

def record_decision(client_id: str, endpoint: str, decision: str) -> None:
    request_counter.labels(client_id=client_id, endpoint=endpoint, decision=decision).inc()

def record_latency(ms: float) -> None:
    latency_histogram.observe(ms)

def record_ai_verdict(client_id: str, classification: str) -> None:
    ai_verdict_counter.labels(client_id=client_id, classification=classification).inc()
    if classification in ("BOT", "ATTACK"):
        blocked_clients_gauge.inc()