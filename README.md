# LLM Gateway with Fallback Routing

The proxy every LLM request runs through: **one OpenAI-compatible endpoint** in front of OpenAI, Anthropic and Ollama, with **automatic provider failover**, **per-team rate limits and budgets**, and full **observability** (Prometheus, OpenTelemetry, Grafana).

```
client (any OpenAI SDK) ──► /v1/chat/completions ──► auth ─► allow-list ─► rate limit ─► budget
                                                                                          │
                                   ┌──────────────── fallback router (circuit breakers) ◄─┘
                                   ▼
                       OpenAI ──► Anthropic ──► Ollama      (order is configurable per virtual model)
```

## Features

| Feature | How |
|---|---|
| OpenAI-compatible API (`/v1/chat/completions`, `/v1/models`, streaming SSE) | FastAPI; works with any OpenAI SDK by changing `base_url` |
| Provider failover | Ordered routes per virtual model (`smart`, `fast`, ...). Retries 5xx/timeouts with jittered backoff; 429s fail over immediately |
| Circuit breakers | Per provider: opens after N consecutive failures, one probe after a cool-down |
| Streaming failover | Falls back until the first chunk is received (after that, bytes are already with the client) |
| Per-team rate limits | Redis token bucket (atomic Lua, uses the Redis clock) with burst; in-memory fallback for dev |
| Per-team budgets | Daily and monthly USD caps from a config price table; HTTP 402 when exhausted |
| Model allow-lists | Glob patterns per team |
| Observability | Prometheus metrics, OpenTelemetry traces (-> collector -> Jaeger), provisioned Grafana dashboard |
| Demo mode | Mock providers + admin API to "kill" a provider live: no API keys needed |

## Quick start (no API keys, no Docker)

```bash
make install                    # creates .venv, installs deps
source .venv/bin/activate
make test                       # run this first
make run                        # http://localhost:8000  (in-memory limits)
```

```bash
curl -s localhost:8000/v1/chat/completions \
  -H "Authorization: Bearer sk-gw-platform-demo" -H "Content-Type: application/json" \
  -d '{"model":"demo","messages":[{"role":"user","content":"hello"}]}'
```

Failover demo (second terminal): `make demo`. It kills `mock-a`, then `mock-b`, and shows the `x-gateway-provider` header change.

## Dashboard

The React dashboard includes an overview, searchable providers, team budgets, and a request playground. Build it before starting (or restart) the gateway:

```bash
cd frontend
npm ci
npm run build
cd ..
```

Open **http://localhost:8000/** and select **Connect**. Use the `ADMIN_API_KEY` from your `.env` for provider and budget views, and a configured team key (for example `PLATFORM_API_KEY`) for the playground. Keys are held only in tab memory and cleared on reload or disconnect. Start with the `demo` model; other models require confirmation in the UI before sending a request that may incur charges.

For frontend development, run `npm run dev` in `frontend/`; Vite serves http://localhost:5173 and proxies API requests to the gateway on port 8000. The production build writes to ignored `app/static/`, which FastAPI serves at `/`. Locally verified with Node 26.13.0 and npm 11.20.0; use the committed lockfile with `npm ci`. Build the frontend before `docker compose up --build` as well, so the existing Dockerfile copies the generated assets with `app/`.

Dashboard counters cover the current gateway process, not a historical date range. A provider marked **Configured** is not actively health-probed. Budgets use the existing UTC spend windows and placeholder prices. The playground shows non-streaming responses and the last 10 successful requests from the current tab; it is not a persistent request log. Configuration editing stays in `config/gateway.yaml`.

Frontend verification: `cd frontend && npm test && npm run build`. `frontend/browser-smoke.mjs` also exercises the live mock flow using an isolated Chrome session with remote debugging on port 9222 and a running gateway. It reads local demo keys from `.env`, temporarily fails `mock-a`, restores it in `finally`, and writes screenshots under `.venv/screenshots/`. Run it only against the local demo setup. Browser testing adds no npm dependencies.

## Full stack (Redis + Prometheus + Grafana + Jaeger)

```bash
cp .env.example .env            # add OPENAI_API_KEY / ANTHROPIC_API_KEY for real providers
docker compose up --build       # add: --profile ollama   for local models
```

| Service | URL |
|---|---|
| Gateway | http://localhost:8000 (docs at `/docs`) |
| Grafana (dashboard "LLM Gateway") | http://localhost:3000 |
| Prometheus | http://localhost:9090 |
| Jaeger traces | http://localhost:16686 |

Generate traffic with `make load`, then watch Grafana while running `make demo`.

## Using it from code

```python
from openai import OpenAI
client = OpenAI(base_url="http://localhost:8000/v1", api_key="sk-gw-platform-demo")
print(client.chat.completions.create(model="fast", messages=[{"role": "user", "content": "hi"}]))
```

Every response carries `x-gateway-provider`, `x-gateway-upstream-model`, `x-gateway-fallback` and `x-gateway-attempts` headers.

## Configuration

Everything lives in `config/gateway.yaml`: providers, virtual models and their fallback order, price table, resilience knobs, teams (key env var, rate limit, budget, allowed models). Secrets are never in the file, only env var names. Clients can also address a provider directly with `provider/model` (e.g. `openai/gpt-4o-mini`), which skips the fallback chain.

**Before using real providers:** edit the model IDs and the `pricing:` table to match your accounts and each provider's current pricing page.

## Endpoints

| Method | Path | Auth |
|---|---|---|
| POST | `/v1/chat/completions` | team key |
| GET | `/v1/models` | team key |
| GET | `/health`, `/ready`, `/metrics` | none |
| GET | `/admin/status` | `ADMIN_API_KEY` |
| POST | `/admin/providers/{name}/fail` `{"fail": true}` (mock providers only) | `ADMIN_API_KEY` |

Errors use the OpenAI shape: `{"error": {"message", "type", "code"}}`. Codes: 401 invalid key, 402 budget exceeded, 403 model not allowed, 404 unknown model, 429 rate limited (with `Retry-After`), 502 all providers failed.

## Layout

```
app/
  main.py            FastAPI routes, auth dependencies
  gateway.py         admission control -> router -> accounting
  router.py          fallback loop, retries, backoff
  circuit_breaker.py ratelimit.py budget.py pricing.py
  providers/         openai_compat (OpenAI, Ollama), anthropic, mock
  metrics.py telemetry.py config.py settings.py
config/gateway.yaml  deploy/ (Prometheus, OTel collector, Grafana)   tests/   scripts/   docs/
```

Read `docs/ARCHITECTURE.md` for design decisions and `docs/PROJECT_PLAN.md` for the build plan, stretch goals and resume bullets.

## Known limitations (by design, and good interview material)

- Budgets are **soft caps**: checked before a request and charged after it, so concurrent requests can overshoot slightly.
- Circuit breaker state is **per process**; with several replicas each learns separately (stretch goal: share it in Redis).
- Streaming can fail over only **before the first chunk**; a mid-stream failure is reported to the client as an SSE error event.
- Chat completions only (text). Tool calls, images and embeddings are not translated for Anthropic yet.
- Cost is an **estimate** from a static price table.

## Testing

`make test` runs unit tests (breaker, token bucket, budgets, router) and API tests (auth, failover, 429, 402, streaming, metrics). The Redis Lua test runs only when `REDIS_URL` is set. CI (`.github/workflows/ci.yml`) runs lint and tests against a Redis service.
