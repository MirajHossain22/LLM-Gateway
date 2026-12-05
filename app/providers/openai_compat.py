"""Adapter for any OpenAI-compatible API: OpenAI itself, Ollama (/v1), vLLM, Groq, OpenRouter..."""
from __future__ import annotations

import json
from typing import Any, AsyncIterator

import httpx

from ._http import map_httpx_error
from .base import Provider, ProviderError, classify_http_error, iter_sse


class OpenAICompatProvider(Provider):
    def __init__(
        self,
        name: str,
        *,
        kind: str = "openai",
        base_url: str,
        api_key: str | None = None,
        requires_key: bool = True,
        timeout_s: float = 60.0,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        super().__init__(name)
        self.kind = kind
        self.base_url = base_url.rstrip("/")
        self._api_key = api_key
        self._requires_key = requires_key
        self._client = client or httpx.AsyncClient(timeout=httpx.Timeout(timeout_s, connect=5.0))

    @property
    def available(self) -> bool:
        return bool(self._api_key) or not self._requires_key

    def _headers(self) -> dict[str, str]:
        headers = {"content-type": "application/json"}
        if self._api_key:
            headers["authorization"] = f"Bearer {self._api_key}"
        return headers

    async def chat(self, payload: dict[str, Any], model: str) -> dict[str, Any]:
        body = {**payload, "model": model, "stream": False}
        body.pop("stream_options", None)
        try:
            resp = await self._client.post(f"{self.base_url}/chat/completions", json=body, headers=self._headers())
        except httpx.HTTPError as exc:
            raise map_httpx_error(exc) from exc
        if resp.status_code >= 400:
            raise classify_http_error(resp.status_code, resp.text)
        try:
            return resp.json()
        except ValueError as exc:
            raise ProviderError("upstream returned invalid JSON", retryable=True, reason="bad_response") from exc

    async def chat_stream(self, payload: dict[str, Any], model: str) -> AsyncIterator[dict[str, Any]]:
        body = {**payload, "model": model, "stream": True, "stream_options": {"include_usage": True}}
        try:
            async with self._client.stream(
                "POST", f"{self.base_url}/chat/completions", json=body, headers=self._headers()
            ) as resp:
                if resp.status_code >= 400:
                    await resp.aread()
                    raise classify_http_error(resp.status_code, resp.text)
                async for _event, data in iter_sse(resp):
                    if data == "[DONE]":
                        return
                    try:
                        yield json.loads(data)
                    except ValueError as exc:
                        raise ProviderError("invalid JSON in upstream stream", reason="bad_response") from exc
        except httpx.HTTPError as exc:
            raise map_httpx_error(exc) from exc

    async def aclose(self) -> None:
        await self._client.aclose()
