"""Fallback routing: ordered routes per virtual model, retries with backoff, circuit breakers."""
from __future__ import annotations

import asyncio
import random
import time
from dataclasses import dataclass, field
from typing import Any, AsyncIterator, Awaitable, Callable, Mapping, Sequence

from . import metrics
from .circuit_breaker import CircuitBreaker, State
from .errors import GatewayError
from .providers.base import Provider, ProviderError
from .telemetry import tracer


@dataclass(frozen=True)
class Route:
    provider: str
    model: str


@dataclass
class Attempt:
    provider: str
    model: str
    outcome: str  # success | error | skipped | client_error
    reason: str | None
    latency_s: float


@dataclass
class RouteMeta:
    requested_model: str
    provider: str = ""
    upstream_model: str = ""
    route_index: int = 0
    attempts: list[Attempt] = field(default_factory=list)

    @property
    def fallback_used(self) -> bool:
        return self.route_index > 0


class Router:
    def __init__(
        self,
        models: Mapping[str, Sequence[Route]],
        providers: Mapping[str, Provider],
        breakers: Mapping[str, CircuitBreaker],
        resilience: Any,
        *,
        sleep: Callable[[float], Awaitable[None]] = asyncio.sleep,
        rng: Callable[[], float] = random.random,
    ) -> None:
        self.models = models
        self.providers = providers
        self.breakers = breakers
        self.res = resilience
        self._sleep = sleep
        self._rng = rng

    # ------------------------------------------------------------------ resolution
    def resolve(self, model: str) -> Sequence[Route]:
        if model in self.models:
            return self.models[model]
        if "/" in model:  # direct addressing, e.g. "openai/gpt-4o-mini": single route, no fallback chain
            provider, upstream = model.split("/", 1)
            if provider in self.providers and upstream:
                return [Route(provider, upstream)]
        raise GatewayError(404, "model_not_found", f"Unknown model '{model}'.")

    def _backoff(self, attempt_no: int) -> float:
        delay = min(self.res.backoff_max_s, self.res.backoff_base_s * (2 ** (attempt_no - 1)))
        return delay * (0.5 + self._rng() / 2)  # jitter: 50-100% of the delay

    def refresh_gauges(self) -> None:
        for name, breaker in self.breakers.items():
            metrics.CIRCUIT_STATE.labels(name).set(int(breaker.state))

    def record_stream_failure(self, provider: str, reason: str) -> None:
        """A stream died after bytes were sent: no fallback is possible, but the breaker must learn."""
        self.breakers[provider].record_failure()
        metrics.PROVIDER_ERRORS.labels(provider, reason).inc()
        self.refresh_gauges()

    # ------------------------------------------------------------------ public API
    async def complete(self, model: str, payload: dict[str, Any]) -> tuple[dict[str, Any], RouteMeta]:
        return await self._execute(model, lambda provider, upstream: provider.chat(payload, upstream))

    async def open_stream(
        self, model: str, payload: dict[str, Any]
    ) -> tuple[tuple[dict[str, Any], AsyncIterator[dict[str, Any]]], RouteMeta]:
        """Open a stream and wait for its FIRST chunk. Until then fallback is still possible."""

        async def invoke(provider: Provider, upstream: str):
            agen = provider.chat_stream(payload, upstream)
            try:
                first = await agen.__anext__()
            except StopAsyncIteration:
                raise ProviderError("upstream closed the stream before sending data", retryable=True, reason="empty_stream") from None
            return first, agen

        return await self._execute(model, invoke)

    # ------------------------------------------------------------------ core loop
    async def _execute(self, model: str, invoke: Callable[[Provider, str], Awaitable[Any]]) -> tuple[Any, RouteMeta]:
        routes = self.resolve(model)
        meta = RouteMeta(requested_model=model)
        max_attempts = self.res.max_attempts_per_route

        for index, route in enumerate(routes):
            provider = self.providers[route.provider]
            breaker = self.breakers[route.provider]

            if not provider.available:
                meta.attempts.append(Attempt(route.provider, route.model, "skipped", "not_configured", 0.0))
                metrics.PROVIDER_SKIPS.labels(route.provider, "not_configured").inc()
                continue
            if not breaker.allow():
                meta.attempts.append(Attempt(route.provider, route.model, "skipped", "circuit_open", 0.0))
                metrics.PROVIDER_SKIPS.labels(route.provider, "circuit_open").inc()
                continue

            for attempt_no in range(1, max_attempts + 1):
                started = time.perf_counter()
                error: ProviderError | None = None
                result: Any = None
                with tracer.start_as_current_span("gateway.provider_call") as span:
                    span.set_attribute("llm.provider", route.provider)
                    span.set_attribute("llm.model", route.model)
                    span.set_attribute("gateway.attempt", attempt_no)
                    try:
                        result = await invoke(provider, route.model)
                    except ProviderError as exc:
                        error = exc
                        span.set_attribute("error", True)
                        span.set_attribute("gateway.error_reason", exc.reason)
                elapsed = time.perf_counter() - started

                if error is None:
                    breaker.record_success()
                    self.refresh_gauges()
                    metrics.PROVIDER_LATENCY.labels(route.provider, "success").observe(elapsed)
                    meta.attempts.append(Attempt(route.provider, route.model, "success", None, elapsed))
                    meta.provider, meta.upstream_model, meta.route_index = route.provider, route.model, index
                    if index > 0:
                        metrics.FALLBACKS.labels(model, routes[0].provider, route.provider).inc()
                    return result, meta

                if not error.fallback:  # the client's request is bad; another provider won't help
                    breaker.record_success()  # the provider itself answered fine
                    meta.attempts.append(Attempt(route.provider, route.model, "client_error", error.reason, elapsed))
                    raise GatewayError(error.status or 400, "upstream_rejected_request", error.message) from error

                breaker.record_failure()
                self.refresh_gauges()
                metrics.PROVIDER_ERRORS.labels(route.provider, error.reason).inc()
                metrics.PROVIDER_LATENCY.labels(route.provider, "error").observe(elapsed)
                meta.attempts.append(Attempt(route.provider, route.model, "error", error.reason, elapsed))

                if error.retryable and attempt_no < max_attempts and breaker.state is not State.OPEN:
                    await self._sleep(self._backoff(attempt_no))
                    continue
                break  # next route

        summary = [
            {"provider": a.provider, "model": a.model, "outcome": a.outcome, "reason": a.reason} for a in meta.attempts
        ]
        errored = any(a.outcome == "error" for a in meta.attempts)
        raise GatewayError(
            502 if errored else 503,
            "all_providers_failed" if errored else "no_provider_available",
            f"No provider could serve model '{model}'.",
            details=summary,
        )
