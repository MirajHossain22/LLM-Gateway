"""Prometheus metrics. Label cardinality is kept bounded on purpose."""
from prometheus_client import Counter, Gauge, Histogram

_BUCKETS = (0.05, 0.1, 0.25, 0.5, 1, 2, 5, 10, 30, 60)

REQUESTS = Counter("llm_gateway_requests_total", "Client requests by outcome.", ["team", "model", "provider", "status"])
LATENCY = Histogram("llm_gateway_request_duration_seconds", "End-to-end request latency.", ["model", "provider"], buckets=_BUCKETS)
PROVIDER_LATENCY = Histogram("llm_gateway_provider_call_duration_seconds", "Single upstream attempt latency.", ["provider", "outcome"], buckets=_BUCKETS)
PROVIDER_ERRORS = Counter("llm_gateway_provider_errors_total", "Upstream failures by reason.", ["provider", "reason"])
PROVIDER_SKIPS = Counter("llm_gateway_provider_skips_total", "Routes skipped without a call.", ["provider", "reason"])
FALLBACKS = Counter("llm_gateway_fallbacks_total", "Requests served by a non-primary route.", ["model", "from_provider", "to_provider"])
CIRCUIT_STATE = Gauge("llm_gateway_circuit_state", "Circuit breaker state: 0 closed, 1 half-open, 2 open.", ["provider"])
TOKENS = Counter("llm_gateway_tokens_total", "Tokens processed.", ["team", "provider", "model", "type"])
COST = Counter("llm_gateway_cost_usd_total", "Estimated spend in USD.", ["team", "provider", "model"])
REJECTED = Counter("llm_gateway_rejected_total", "Requests rejected before reaching a provider.", ["team", "reason"])
