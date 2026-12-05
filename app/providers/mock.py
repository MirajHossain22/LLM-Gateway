"""Fake provider for demos and tests. Can be 'killed' at runtime via the admin API."""
from __future__ import annotations

import asyncio
import random
import time
import uuid
from typing import Any, AsyncIterator, Callable

from .base import Provider, ProviderError, estimate_tokens, make_chunk, message_text


class MockProvider(Provider):
    kind = "mock"

    def __init__(
        self,
        name: str,
        *,
        failure_rate: float = 0.0,
        latency_ms: int = 50,
        rng: Callable[[], float] = random.random,
    ) -> None:
        super().__init__(name)
        self.failure_rate = failure_rate
        self.latency_ms = latency_ms
        self.force_fail = False
        self._rng = rng

    async def _simulate(self) -> None:
        if self.latency_ms:
            await asyncio.sleep(self.latency_ms / 1000)
        if self.force_fail or self._rng() < self.failure_rate:
            raise ProviderError(f"{self.name}: simulated outage", status=503, retryable=True, reason="http_5xx")

    def _reply(self, payload: dict[str, Any], model: str) -> tuple[str, int]:
        messages = payload["messages"]
        last_user = next((message_text(m.get("content")) for m in reversed(messages) if m.get("role") == "user"), "")
        prompt_tokens = estimate_tokens("".join(message_text(m.get("content")) for m in messages))
        return f"[{self.name}/{model}] You said: {last_user}", prompt_tokens

    async def chat(self, payload: dict[str, Any], model: str) -> dict[str, Any]:
        await self._simulate()
        text, prompt_tokens = self._reply(payload, model)
        completion_tokens = estimate_tokens(text)
        return {
            "id": f"chatcmpl-{uuid.uuid4().hex}",
            "object": "chat.completion",
            "created": int(time.time()),
            "model": model,
            "choices": [{"index": 0, "message": {"role": "assistant", "content": text}, "finish_reason": "stop"}],
            "usage": {
                "prompt_tokens": prompt_tokens,
                "completion_tokens": completion_tokens,
                "total_tokens": prompt_tokens + completion_tokens,
            },
        }

    async def chat_stream(self, payload: dict[str, Any], model: str) -> AsyncIterator[dict[str, Any]]:
        await self._simulate()  # failing here (before any chunk) is what makes streaming fallback possible
        text, prompt_tokens = self._reply(payload, model)
        cid, created = f"chatcmpl-{uuid.uuid4().hex}", int(time.time())
        words = text.split(" ")
        for i, word in enumerate(words):
            delta: dict[str, Any] = {"content": word + ("" if i == len(words) - 1 else " ")}
            if i == 0:
                delta["role"] = "assistant"
            yield make_chunk(cid, model, created, delta=delta)
            await asyncio.sleep(0.005)
        yield make_chunk(cid, model, created, finish_reason="stop")
        completion_tokens = estimate_tokens(text)
        yield make_chunk(
            cid,
            model,
            created,
            usage={
                "prompt_tokens": prompt_tokens,
                "completion_tokens": completion_tokens,
                "total_tokens": prompt_tokens + completion_tokens,
            },
        )
