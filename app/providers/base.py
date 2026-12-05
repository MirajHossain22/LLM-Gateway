"""Provider interface, error classification and small shared helpers (no third-party imports)."""
from __future__ import annotations

import abc
from typing import Any, AsyncIterator


class ProviderError(Exception):
    """A failed upstream call, pre-classified so the router can decide what to do."""

    def __init__(
        self,
        message: str,
        *,
        status: int | None = None,
        retryable: bool = False,  # worth retrying on the SAME provider
        fallback: bool = True,  # worth trying the NEXT provider (False = client's fault)
        reason: str = "error",  # low-cardinality label for metrics
    ) -> None:
        super().__init__(message)
        self.message = message
        self.status = status
        self.retryable = retryable
        self.fallback = fallback
        self.reason = reason


def classify_http_error(status: int, body: str) -> ProviderError:
    msg = f"upstream returned HTTP {status}: {body[:300]}"
    if status in (400, 413, 422):
        return ProviderError(msg, status=status, fallback=False, reason="bad_request")
    if status in (401, 403):  # our credentials are bad -> another provider may work
        return ProviderError(msg, status=status, reason="auth")
    if status == 404:  # model not found at this provider
        return ProviderError(msg, status=status, reason="not_found")
    if status == 429:  # provider is throttling us -> fail over immediately, don't hammer it
        return ProviderError(msg, status=status, reason="rate_limited")
    if status >= 500 or status in (408, 409, 425):
        return ProviderError(msg, status=status, retryable=True, reason="http_5xx")
    return ProviderError(msg, status=status, fallback=False, reason="bad_request")


class Provider(abc.ABC):
    kind = "base"

    def __init__(self, name: str) -> None:
        self.name = name

    @property
    def available(self) -> bool:
        """False when the provider is not usable (e.g. missing API key); the router skips it."""
        return True

    @abc.abstractmethod
    async def chat(self, payload: dict[str, Any], model: str) -> dict[str, Any]:
        """Return a complete OpenAI-format chat.completion dict."""

    @abc.abstractmethod
    def chat_stream(self, payload: dict[str, Any], model: str) -> AsyncIterator[dict[str, Any]]:
        """Yield OpenAI-format chat.completion.chunk dicts. Errors before the first chunk enable fallback."""

    async def aclose(self) -> None:
        return None


def message_text(content: Any) -> str:
    if content is None:
        return ""
    if isinstance(content, str):
        return content
    return "".join(p.get("text", "") for p in content if isinstance(p, dict) and p.get("type") == "text")


def estimate_tokens(text: str) -> int:
    """Rough fallback (~4 chars/token) used only when a provider reports no usage."""
    return max(1, len(text) // 4) if text else 0


def make_chunk(
    cid: str,
    model: str,
    created: int,
    *,
    delta: dict[str, Any] | None = None,
    finish_reason: str | None = None,
    usage: dict[str, int] | None = None,
) -> dict[str, Any]:
    chunk: dict[str, Any] = {"id": cid, "object": "chat.completion.chunk", "created": created, "model": model}
    if usage is not None:
        chunk["choices"] = []
        chunk["usage"] = usage
    else:
        chunk["choices"] = [{"index": 0, "delta": delta or {}, "finish_reason": finish_reason}]
    return chunk


async def iter_sse(response: Any) -> AsyncIterator[tuple[str | None, str]]:
    """Parse a Server-Sent Events body into (event, data) pairs."""
    event: str | None = None
    async for line in response.aiter_lines():
        if not line:
            event = None
            continue
        if line.startswith(":"):
            continue
        if line.startswith("event:"):
            event = line[6:].strip()
        elif line.startswith("data:"):
            yield event, line[5:].strip()
