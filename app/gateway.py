"""Gateway: auth -> admission (allow-list, rate limit, budget) -> routing -> accounting."""
from __future__ import annotations

import fnmatch
import hashlib
import json
import logging
import math
import os
import time
from typing import Any, AsyncIterator, Mapping

from . import metrics
from .budget import BudgetTracker, MemoryBudgetStore, RedisBudgetStore
from .circuit_breaker import CircuitBreaker
from .errors import GatewayError
from .pricing import compute_cost
from .providers import build_providers
from .providers.base import ProviderError, estimate_tokens, message_text
from .ratelimit import MemoryTokenBucket, RedisTokenBucket
from .router import Route, Router, RouteMeta
from .telemetry import tracer

log = logging.getLogger("llm_gateway")


def _digest(key: str) -> str:
    return hashlib.sha256(key.encode("utf-8")).hexdigest()


class Gateway:
    def __init__(
        self,
        *,
        cfg: Any,
        providers: Mapping[str, Any],
        router: Router,
        limiter: Any,
        budget: BudgetTracker,
        ping: Any = None,
        closers: list[Any] | None = None,
        fail_open: bool = True,
        env: Mapping[str, str] | None = None,
    ) -> None:
        self.cfg = cfg
        self.providers = providers
        self.router = router
        self.limiter = limiter
        self.budget = budget
        self._ping = ping
        self._closers = closers or []
        self._fail_open = fail_open
        env = os.environ if env is None else env
        self._teams_by_digest: dict[str, Any] = {}
        for team in cfg.teams:
            key = env.get(team.api_key_env)
            if not key:
                log.warning("team '%s': env var %s is not set, so this team cannot authenticate", team.name, team.api_key_env)
                continue
            self._teams_by_digest[_digest(key)] = team

    # ------------------------------------------------------------------ auth + helpers
    def authenticate(self, token: str) -> Any | None:
        return self._teams_by_digest.get(_digest(token))

    @staticmethod
    def model_allowed(team: Any, model: str) -> bool:
        return any(fnmatch.fnmatchcase(model, pattern) for pattern in team.allowed_models)

    def visible_models(self, team: Any) -> list[str]:
        return [name for name in self.cfg.models if self.model_allowed(team, name)]

    def _label(self, model: str) -> str:
        return model if model in self.cfg.models else "direct"  # keeps Prometheus label cardinality bounded

    # ------------------------------------------------------------------ admission control
    async def admit(self, team: Any, model: str) -> None:
        self.router.resolve(model)  # 404 early for unknown models
        if not self.model_allowed(team, model):
            metrics.REJECTED.labels(team.name, "model_not_allowed").inc()
            raise GatewayError(403, "model_not_allowed", f"Team '{team.name}' is not allowed to use model '{model}'.")

        rl = team.rate_limit
        capacity = float(rl.burst or rl.requests_per_minute)
        result = None
        try:
            result = await self.limiter.acquire(f"rl:{team.name}", capacity, rl.requests_per_minute / 60.0)
        except Exception:
            log.exception("rate limiter backend unavailable")
            if not self._fail_open:
                raise GatewayError(503, "rate_limiter_unavailable", "Rate limiter backend is unavailable.") from None
        if result is not None and not result.allowed:
            metrics.REJECTED.labels(team.name, "rate_limited").inc()
            raise GatewayError(
                429,
                "rate_limit_exceeded",
                f"Rate limit exceeded for team '{team.name}'.",
                headers={"retry-after": str(max(1, math.ceil(result.retry_after_s)))},
            )

        period = None
        try:
            period = await self.budget.exceeded(team)
        except Exception:
            log.exception("budget backend unavailable")
            if not self._fail_open:
                raise GatewayError(503, "budget_backend_unavailable", "Budget backend is unavailable.") from None
        if period:
            metrics.REJECTED.labels(team.name, "budget_exceeded").inc()
            raise GatewayError(402, "budget_exceeded", f"Team '{team.name}' has exhausted its {period} budget.")

    # ------------------------------------------------------------------ request handling
    async def chat(self, team: Any, payload: dict[str, Any]) -> tuple[dict[str, Any], RouteMeta]:
        model = payload["model"]
        await self.admit(team, model)
        started = time.perf_counter()
        with tracer.start_as_current_span("gateway.chat") as span:
            span.set_attribute("gateway.team", team.name)
            span.set_attribute("gateway.model", model)
            try:
                response, meta = await self.router.complete(model, payload)
            except GatewayError as exc:
                metrics.REQUESTS.labels(team.name, self._label(model), "none", str(exc.status)).inc()
                raise
            span.set_attribute("llm.provider", meta.provider)
            span.set_attribute("gateway.fallback", meta.fallback_used)

        usage = response.get("usage") or {}
        prompt = usage.get("prompt_tokens")
        completion = usage.get("completion_tokens")
        if prompt is None or completion is None:
            reply = "".join(message_text((c.get("message") or {}).get("content")) for c in response.get("choices", []))
            prompt, completion = self._estimate_prompt(payload), estimate_tokens(reply)
        await self._account(team, model, meta, prompt, completion, time.perf_counter() - started)
        return response, meta

    async def chat_stream(self, team: Any, payload: dict[str, Any]) -> tuple[AsyncIterator[str], RouteMeta]:
        model = payload["model"]
        await self.admit(team, model)
        started = time.perf_counter()
        try:
            (first, agen), meta = await self.router.open_stream(model, payload)
        except GatewayError as exc:
            metrics.REQUESTS.labels(team.name, self._label(model), "none", str(exc.status)).inc()
            raise

        async def events() -> AsyncIterator[str]:
            usage: dict[str, Any] | None = None
            chars = 0
            status = 200
            try:
                chunk = first
                while True:
                    if chunk.get("usage"):
                        usage = chunk["usage"]
                    for choice in chunk.get("choices") or []:
                        chars += len((choice.get("delta") or {}).get("content") or "")
                    yield f"data: {json.dumps(chunk, separators=(',', ':'))}\n\n"
                    try:
                        chunk = await agen.__anext__()
                    except StopAsyncIteration:
                        break
                yield "data: [DONE]\n\n"
            except Exception as exc:  # mid-stream failure: too late for fallback, so tell the client and learn from it
                status = 502
                reason = exc.reason if isinstance(exc, ProviderError) else "internal"
                self.router.record_stream_failure(meta.provider, reason)
                error = {"error": {"message": str(exc), "type": "upstream_stream_error", "code": reason}}
                yield f"data: {json.dumps(error)}\n\n"
                yield "data: [DONE]\n\n"
            finally:
                await agen.aclose()
                prompt = (usage or {}).get("prompt_tokens")
                completion = (usage or {}).get("completion_tokens")
                if prompt is None or completion is None:
                    prompt, completion = self._estimate_prompt(payload), max(0, chars // 4)
                await self._account(team, model, meta, prompt, completion, time.perf_counter() - started, status)

        return events(), meta

    @staticmethod
    def _estimate_prompt(payload: dict[str, Any]) -> int:
        return estimate_tokens("".join(message_text(m.get("content")) for m in payload.get("messages", [])))

    async def _account(
        self, team: Any, model: str, meta: RouteMeta, prompt: int, completion: int, latency_s: float, status: int = 200
    ) -> None:
        label = self._label(model)
        cost = compute_cost(self.cfg.pricing, meta.provider, meta.upstream_model, prompt, completion)
        metrics.REQUESTS.labels(team.name, label, meta.provider, str(status)).inc()
        metrics.LATENCY.labels(label, meta.provider).observe(latency_s)
        metrics.TOKENS.labels(team.name, meta.provider, label, "prompt").inc(prompt)
        metrics.TOKENS.labels(team.name, meta.provider, label, "completion").inc(completion)
        if cost > 0:
            metrics.COST.labels(team.name, meta.provider, label).inc(cost)
        try:
            await self.budget.record(team.name, cost)
        except Exception:
            log.exception("failed to record spend for team '%s'", team.name)
        log.info(
            "request team=%s model=%s provider=%s upstream=%s fallback=%s attempts=%d status=%d "
            "latency_ms=%d prompt_tokens=%d completion_tokens=%d cost_usd=%.6f",
            team.name, model, meta.provider, meta.upstream_model, meta.fallback_used, len(meta.attempts),
            status, int(latency_s * 1000), prompt, completion, cost,
        )

    # ------------------------------------------------------------------ admin / lifecycle
    def refresh_gauges(self) -> None:
        self.router.refresh_gauges()

    async def status(self) -> dict[str, Any]:
        providers = {
            name: {
                "kind": p.kind,
                "available": p.available,
                "circuit": self.router.breakers[name].state.name.lower(),
            }
            for name, p in self.providers.items()
        }
        teams: dict[str, Any] = {}
        for team in self.cfg.teams:
            try:
                usage = await self.budget.usage(team.name)
            except Exception:
                usage = None
            teams[team.name] = {
                "usage": usage,
                "budget": {"daily_usd": team.budget.daily_usd, "monthly_usd": team.budget.monthly_usd},
                "rate_limit": {"requests_per_minute": team.rate_limit.requests_per_minute, "burst": team.rate_limit.burst},
            }
        return {"providers": providers, "teams": teams}

    async def ready(self) -> bool:
        if self._ping is None:
            return True
        try:
            await self._ping()
            return True
        except Exception:
            return False

    async def aclose(self) -> None:
        for closer in self._closers:
            try:
                await closer()
            except Exception:
                log.exception("error while closing a resource")


def build_gateway(settings: Any, cfg: Any, env: Mapping[str, str] | None = None) -> Gateway:
    providers = build_providers(cfg.providers, env)
    res = cfg.resilience
    breakers = {name: CircuitBreaker(res.breaker_failure_threshold, res.breaker_recovery_s) for name in providers}
    models = {name: [Route(r.provider, r.model) for r in vm.routes] for name, vm in cfg.models.items()}
    router = Router(models, providers, breakers, res)
    closers: list[Any] = [p.aclose for p in providers.values()]

    ping = None
    if settings.store == "redis":
        import redis.asyncio as aioredis

        client = aioredis.from_url(settings.redis_url, decode_responses=True)
        limiter: Any = RedisTokenBucket(client)
        budget = BudgetTracker(RedisBudgetStore(client))
        ping = client.ping

        async def close_redis() -> None:
            close = getattr(client, "aclose", None)
            await (close() if close else client.close())

        closers.append(close_redis)
    else:
        limiter = MemoryTokenBucket()
        budget = BudgetTracker(MemoryBudgetStore())

    return Gateway(
        cfg=cfg, providers=providers, router=router, limiter=limiter, budget=budget,
        ping=ping, closers=closers, fail_open=settings.fail_open, env=env,
    )
