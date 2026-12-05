# Architecture

## Request lifecycle

```mermaid
sequenceDiagram
    participant C as Client
    participant G as Gateway (FastAPI)
    participant R as Redis
    participant P1 as Provider 1 (OpenAI)
    participant P2 as Provider 2 (Anthropic)
    C->>G: POST /v1/chat/completions (Bearer team key)
    G->>G: authenticate (sha256 lookup) + model allow-list
    G->>R: token bucket (Lua, atomic)
    G->>R: read daily/monthly spend
    G->>P1: attempt 1
    P1--xG: 503
    G->>P1: attempt 2 (jittered backoff)
    P1--xG: 503  (breaker counts failures)
    G->>P2: fallback route
    P2-->>G: 200
    G->>R: add cost to team spend
    G-->>C: 200 + x-gateway-provider: anthropic, x-gateway-fallback: true
```

## Components

| Module | Responsibility |
|---|---|
| `main.py` | HTTP layer only: parse, authenticate, translate `GatewayError` to JSON, stream SSE |
| `gateway.py` | Orchestration: admission (allow-list, rate limit, budget), call router, record metrics/cost/logs |
| `router.py` | Ordered fallback per virtual model; retry policy; breaker checks; builds `RouteMeta` |
| `providers/*` | Translate to/from each vendor API; **classify** errors (`retryable`, `fallback`, `reason`) |
| `circuit_breaker.py` | CLOSED -> OPEN -> HALF_OPEN state machine, injectable clock for tests |
| `ratelimit.py` | Token bucket: Redis Lua (prod) / memory (dev, tests) behind the same interface |
| `budget.py`, `pricing.py` | Spend windows (UTC day/month keys with TTL) and cost from a price table |
| `metrics.py`, `telemetry.py` | Prometheus metrics; OpenTelemetry spans (`gateway.chat` > `gateway.provider_call`) |

## Error policy (the heart of the router)

| Upstream result | Retry same provider? | Fail over? | Counts toward breaker? |
|---|---|---|---|
| 5xx, 408, timeout, connection error | yes (up to `max_attempts_per_route`, jittered exponential backoff) | yes | yes |
| 429 | no | **immediately** | yes |
| 401 / 403 (our credentials) | no | yes | yes |
| 404 (model missing at that provider) | no | yes | yes |
| 400 / 413 / 422 (bad request) | no | **no**: returned to the client as-is | no (provider is healthy) |

## Design decisions and trade-offs

1. **Normalise on the OpenAI format.** Providers translate to/from it, so clients and the router see one shape. Ollama is used through its OpenAI-compatible `/v1` endpoint, so one adapter serves both.
2. **Classify errors at the adapter, decide at the router.** Adapters know what a vendor's 529 means; the router only reads `retryable` / `fallback`. Adding a provider never touches routing logic.
3. **Token bucket in Lua on the Redis clock.** Refill + take must be one atomic step, and replicas must not disagree about time.
4. **Soft budgets.** Exact enforcement would need reservation of estimated cost before the call and settlement after. Soft caps are simpler and the overshoot is bounded by in-flight requests. This is documented, not hidden.
5. **Streaming fallback window.** The router waits for the first chunk before committing; after that the client has bytes and a silent switch would corrupt the answer. Mid-stream failures emit an SSE error event and still feed the breaker.
6. **Fail-open on Redis outage** (configurable). A gateway outage is usually worse than briefly unenforced limits.
7. **Bounded metric labels.** `model` is the virtual model name or `direct`, never a client-chosen string.
8. **Per-process breakers.** Simple and fast; replicas converge independently. Sharing state in Redis is a listed stretch goal.

## Metrics

`llm_gateway_requests_total{team,model,provider,status}`, `llm_gateway_request_duration_seconds`, `llm_gateway_provider_call_duration_seconds`, `llm_gateway_provider_errors_total{provider,reason}`, `llm_gateway_provider_skips_total`, `llm_gateway_fallbacks_total{model,from_provider,to_provider}`, `llm_gateway_circuit_state{provider}` (0 closed, 1 half-open, 2 open), `llm_gateway_tokens_total`, `llm_gateway_cost_usd_total`, `llm_gateway_rejected_total{team,reason}`.
