# Project plan: LLM Gateway with Fallback Routing

## 1. Goal

Build the proxy every LLM request in a company runs through: one OpenAI-compatible endpoint, **per-team budgets and rate limits**, and **provider failover** across OpenAI, Anthropic and Ollama, with metrics and traces.

**Why it impresses:** it is infrastructure engineering applied to AI (reliability, cost control, observability), not another chatbot. It shows backend design, failure handling, Redis, and production thinking.

**Non-goals (v1):** a chat UI, fine-tuning, a prompt library, billing/invoicing, multi-tenant SaaS auth.

## 2. Stack (decisions)

| Area | Choice | Why |
|---|---|---|
| Language/framework | Python 3.12 + FastAPI (the infographic allows Go too) | fastest to build and explain; async + SSE are first-class |
| HTTP client | httpx (async) | streaming + `MockTransport` for tests |
| Rate limiting | Redis token bucket via Lua | atomic, shared across replicas |
| Metrics | Prometheus (`prometheus_client`) | standard, scrape-based |
| Tracing | OpenTelemetry -> Collector -> Jaeger | vendor-neutral |
| Dashboards | Grafana (provisioned JSON) | visible demo value |
| Providers | OpenAI, Anthropic, Ollama (+ mock for demos/tests) | matches the spec |
| Packaging | Docker + docker-compose, GitHub Actions CI | one-command run |

## 3. Scope status

The zip contains a working scaffold for all v1 features. **Treat it as unverified until you run it:** the core logic (breaker, token bucket, budgets, router, gateway flow, provider translation) was exercised in a sandbox without network access, but the FastAPI layer, the Redis Lua script, Docker stack and real vendor APIs have not been run end to end. Day 1 and 2 below close that gap.

## 4. Day-wise plan (about 5 days)

**Day 1: run it and own it**
- [ ] `make install && make test`; fix anything red (minimal changes).
- [ ] `make run`, call `demo` model with curl; run `make demo`.
- [ ] Read in this order: `router.py` -> `providers/base.py` -> `gateway.py` -> `main.py`. Be able to explain the error policy table from `ARCHITECTURE.md`.
- Done when: tests green, failover demo prints provider changes.

**Day 2: real providers**
- [ ] Put keys in `.env`; set valid model IDs and prices in `config/gateway.yaml`.
- [ ] Verify non-streaming and streaming against OpenAI, Anthropic and Ollama; check token usage and cost numbers.
- [ ] Force a real failover (wrong key or unreachable `base_url` on the primary).
- Done when: `smart` and `fast` work for each provider, and a deliberate failure falls over.

**Day 3: full stack**
- [ ] `docker compose up --build`; confirm Redis-backed limits (two quick bursts, 429 with `Retry-After`).
- [ ] Grafana dashboard shows traffic, fallbacks, circuit state, spend. Jaeger shows `gateway.chat` > `gateway.provider_call`.
- [ ] Add 1-2 screenshots/GIF to `docs/`.
- Done when: `make load` + `make demo` visibly move the dashboard.

**Day 4: harden and extend**
- [ ] Run `make load` and record real numbers: req/s, p95, gateway overhead vs direct call.
- [ ] Pick **one** stretch goal (section 6). Add tests first.
- Done when: new feature has tests and a README line.

**Day 5: showcase**
- [ ] README polish (screenshots, architecture diagram, honest limitations), CI badge.
- [ ] Deploy to Render with `render.yaml` (verify its fields against Render docs) or keep a recorded demo.
- [ ] Fill the resume bullets below with your own measured numbers.

## 5. Acceptance criteria (definition of done)

1. `pytest` passes locally and in CI; `ruff check .` passes.
2. A client using the OpenAI SDK with only `base_url` changed gets answers from each provider.
3. Killing the primary provider (mock or real) results in `200` from the next route with `x-gateway-fallback: true`.
4. After N consecutive failures the breaker opens and the dead provider stops being called until the cool-down.
5. A team above its burst gets `429` + `Retry-After`; above its budget gets `402`; a disallowed model gets `403`.
6. Streaming works and fails over before the first chunk.
7. Grafana dashboard, `/metrics` and Jaeger traces show the above.
8. No secret in git; `.env` is ignored; keys only via env vars.

## 6. Stretch goals (pick one at a time)

1. **Token-based rate limits (TPM)** in addition to requests/min.
2. **Shared circuit breaker state in Redis** so replicas agree.
3. **Budget reservation** (estimate before, settle after) for hard caps.
4. **Admin UI** (React) for teams, usage and provider health, reading `/admin/status`.
5. **Response cache** (exact-match first, semantic later) with hit-rate metric.
6. **Tool/function calling and image inputs** translated for Anthropic.
7. **Embeddings endpoint** and a second provider type.
8. **Hot-reload config** and per-key (not per-team) quotas stored in Postgres.
9. **Load-based routing** (latency-aware or cost-aware ordering).

## 7. Risks

| Risk | Mitigation |
|---|---|
| Model IDs/prices go stale | They live in YAML with a "verify" comment; add a startup warning for unpriced models |
| Provider API drift (Anthropic events, OpenAI fields) | Adapter tests with recorded payloads; check official docs before changing adapters |
| Breaker flapping | Tune `breaker_failure_threshold` / `breaker_recovery_s`; add success-rate window later |
| Redis outage | `FAIL_OPEN` switch; `/ready` reports store health |
| Overclaiming in your README/CV | Only state numbers you measured; keep the limitations section |

## 8. Resume bullets (replace the brackets with YOUR measured numbers)

- Built an OpenAI-compatible **LLM gateway** (Python/FastAPI) routing requests across OpenAI, Anthropic and Ollama with ordered **fallback, retries with jittered backoff and per-provider circuit breakers**.
- Implemented **per-team rate limiting** (atomic Redis Lua token bucket) and **USD budgets** with daily/monthly caps; enforced model allow-lists and returned OpenAI-style errors (429/402/403).
- Added **observability**: Prometheus metrics, OpenTelemetry traces and a provisioned Grafana dashboard; containerised with Docker Compose and CI on GitHub Actions.
- Load-tested at [X] req/s with [Y] ms p95 gateway overhead; failover to a secondary provider in [Z] ms during a simulated outage.

## 9. 60-second pitch

"Teams were calling LLM providers directly, so one outage or one runaway script took things down or burned budget. I built a gateway they all call instead. It exposes the OpenAI API, so nothing changes for clients, but behind it each team has a rate limit and a spend cap, and if a provider fails the request retries and then fails over to the next one. A circuit breaker stops us from hammering a dead provider. Everything is measured in Prometheus and traced with OpenTelemetry, and I can kill a provider live and show the dashboard react."

## 10. Likely interview questions

- *Why not retry every error?* Retrying a 400 can't succeed and a 429 means the provider is throttling; the policy table separates these.
- *How do you avoid a thundering herd on a recovering provider?* Half-open allows one probe; backoff is jittered.
- *Why Lua for the token bucket?* Refill-and-take must be atomic across replicas; the script uses the Redis clock.
- *What happens if Redis dies?* Configurable fail-open or fail-closed; readiness reports it.
- *Can a team exceed its budget?* Slightly, by in-flight requests (soft cap); the fix is reservation (stretch goal 3).
- *How does streaming fail over?* Only until the first chunk is received; later failures are signalled with an SSE error and recorded by the breaker.
- *How would you scale it?* Stateless replicas behind a load balancer; limits and budgets in Redis; share breaker state; add Redis Cluster if needed.
