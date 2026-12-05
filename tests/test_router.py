from types import SimpleNamespace

import pytest

from app.circuit_breaker import CircuitBreaker, State
from app.errors import GatewayError
from app.providers.base import Provider, ProviderError
from app.providers.mock import MockProvider
from app.router import Route, Router


async def _no_sleep(_):
    return None


class Scripted(Provider):
    """Provider whose behaviour is a list of outcomes: an Exception is raised, anything else is returned."""

    kind = "scripted"

    def __init__(self, name, outcomes):
        super().__init__(name)
        self.outcomes = list(outcomes)
        self.calls = 0

    async def chat(self, payload, model):
        self.calls += 1
        outcome = self.outcomes.pop(0) if self.outcomes else "ok"
        if isinstance(outcome, Exception):
            raise outcome
        return {"choices": [{"message": {"content": outcome}}], "usage": {"prompt_tokens": 1, "completion_tokens": 1}}

    async def chat_stream(self, payload, model):
        self.calls += 1
        outcome = self.outcomes.pop(0) if self.outcomes else "ok"
        if isinstance(outcome, Exception):
            raise outcome
        yield {"choices": [{"delta": {"content": outcome}}]}


def make_router(providers, chain, threshold=2):
    models = {"m": [Route(p, f"{p}-model") for p in chain]}
    breakers = {name: CircuitBreaker(threshold, 30) for name in providers}
    res = SimpleNamespace(max_attempts_per_route=2, backoff_base_s=0, backoff_max_s=0)
    return Router(models, providers, breakers, res, sleep=_no_sleep), breakers


def server_error():
    return ProviderError("boom", status=503, retryable=True, reason="http_5xx")


PAYLOAD = {"model": "m", "messages": [{"role": "user", "content": "hi"}]}


@pytest.mark.anyio
async def test_primary_serves_when_healthy():
    a, b = Scripted("a", ["from-a"]), Scripted("b", ["from-b"])
    router, _ = make_router({"a": a, "b": b}, ["a", "b"])
    resp, meta = await router.complete("m", PAYLOAD)
    assert resp["choices"][0]["message"]["content"] == "from-a"
    assert meta.provider == "a" and not meta.fallback_used and b.calls == 0


@pytest.mark.anyio
async def test_retry_on_same_provider_before_falling_back():
    a, b = Scripted("a", [server_error(), "recovered"]), Scripted("b", [])
    router, _ = make_router({"a": a, "b": b}, ["a", "b"], threshold=5)
    resp, meta = await router.complete("m", PAYLOAD)
    assert meta.provider == "a" and a.calls == 2 and b.calls == 0
    assert [x.outcome for x in meta.attempts] == ["error", "success"]


@pytest.mark.anyio
async def test_falls_back_after_retries_are_exhausted():
    a, b = Scripted("a", [server_error(), server_error()]), Scripted("b", ["from-b"])
    router, _ = make_router({"a": a, "b": b}, ["a", "b"], threshold=5)
    _, meta = await router.complete("m", PAYLOAD)
    assert meta.provider == "b" and meta.fallback_used and a.calls == 2


@pytest.mark.anyio
async def test_rate_limited_provider_fails_over_immediately_without_retry():
    a = Scripted("a", [ProviderError("429", status=429, reason="rate_limited")])
    b = Scripted("b", ["from-b"])
    router, _ = make_router({"a": a, "b": b}, ["a", "b"])
    _, meta = await router.complete("m", PAYLOAD)
    assert meta.provider == "b" and a.calls == 1


@pytest.mark.anyio
async def test_client_errors_are_not_retried_or_failed_over():
    a = Scripted("a", [ProviderError("bad request", status=400, fallback=False, reason="bad_request")])
    b = Scripted("b", ["from-b"])
    router, breakers = make_router({"a": a, "b": b}, ["a", "b"])
    with pytest.raises(GatewayError) as exc:
        await router.complete("m", PAYLOAD)
    assert exc.value.status == 400 and b.calls == 0
    assert breakers["a"].state is State.CLOSED  # the provider itself is healthy


@pytest.mark.anyio
async def test_open_circuit_is_skipped_without_a_call():
    a, b = Scripted("a", []), Scripted("b", ["from-b"])
    router, breakers = make_router({"a": a, "b": b}, ["a", "b"])
    breakers["a"].record_failure()
    breakers["a"].record_failure()
    assert breakers["a"].state is State.OPEN
    _, meta = await router.complete("m", PAYLOAD)
    assert a.calls == 0 and meta.provider == "b"
    assert meta.attempts[0].outcome == "skipped" and meta.attempts[0].reason == "circuit_open"


@pytest.mark.anyio
async def test_unconfigured_provider_is_skipped():
    class NoKey(Scripted):
        available = property(lambda self: False)

    a, b = NoKey("a", []), Scripted("b", ["from-b"])
    router, _ = make_router({"a": a, "b": b}, ["a", "b"])
    _, meta = await router.complete("m", PAYLOAD)
    assert a.calls == 0 and meta.provider == "b" and meta.attempts[0].reason == "not_configured"


@pytest.mark.anyio
async def test_all_routes_failing_raises_502_with_attempt_details():
    a, b = Scripted("a", [server_error()] * 2), Scripted("b", [server_error()] * 2)
    router, _ = make_router({"a": a, "b": b}, ["a", "b"], threshold=9)
    with pytest.raises(GatewayError) as exc:
        await router.complete("m", PAYLOAD)
    assert exc.value.status == 502 and exc.value.code == "all_providers_failed"
    assert len(exc.value.details) == 4


@pytest.mark.anyio
async def test_unknown_model_and_direct_addressing():
    a = Scripted("a", ["direct"])
    router, _ = make_router({"a": a}, ["a"])
    with pytest.raises(GatewayError) as exc:
        await router.complete("ghost", PAYLOAD)
    assert exc.value.status == 404
    resp, meta = await router.complete("a/any-model", PAYLOAD)
    assert meta.upstream_model == "any-model" and resp["choices"][0]["message"]["content"] == "direct"


@pytest.mark.anyio
async def test_stream_falls_back_before_first_chunk():
    a, b = Scripted("a", [server_error()] * 2), Scripted("b", ["hello"])
    router, _ = make_router({"a": a, "b": b}, ["a", "b"], threshold=9)
    (first, agen), meta = await router.open_stream("m", PAYLOAD)
    assert meta.provider == "b" and first["choices"][0]["delta"]["content"] == "hello"
    await agen.aclose()


@pytest.mark.anyio
async def test_mock_provider_force_fail_flag():
    a, b = MockProvider("a", latency_ms=0), MockProvider("b", latency_ms=0)
    router, _ = make_router({"a": a, "b": b}, ["a", "b"])
    a.force_fail = True
    _, meta = await router.complete("m", PAYLOAD)
    assert meta.provider == "b"
    a.force_fail = False
