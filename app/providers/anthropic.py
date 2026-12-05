"""Adapter for the Anthropic Messages API, translated to/from the OpenAI chat format."""
from __future__ import annotations

import json
import time
import uuid
from typing import Any, AsyncIterator

import httpx

from ._http import map_httpx_error
from .base import Provider, ProviderError, classify_http_error, iter_sse, make_chunk, message_text

STOP_MAP = {"end_turn": "stop", "stop_sequence": "stop", "max_tokens": "length", "tool_use": "tool_calls"}


def to_anthropic_payload(payload: dict[str, Any], model: str, default_max_tokens: int) -> dict[str, Any]:
    system_parts: list[str] = []
    messages: list[dict[str, str]] = []
    for msg in payload["messages"]:
        role = msg.get("role")
        text = message_text(msg.get("content"))
        if role in ("system", "developer"):
            system_parts.append(text)
        elif role in ("user", "assistant"):
            messages.append({"role": role, "content": text})
        else:
            raise ProviderError(f"unsupported message role '{role}'", status=400, fallback=False, reason="bad_request")
    body: dict[str, Any] = {
        "model": model,
        "messages": messages,
        "max_tokens": payload.get("max_tokens") or default_max_tokens,
    }
    if system_parts:
        body["system"] = "\n\n".join(system_parts)
    for key in ("temperature", "top_p"):
        if payload.get(key) is not None:
            body[key] = payload[key]
    stop = payload.get("stop")
    if stop:
        body["stop_sequences"] = [stop] if isinstance(stop, str) else list(stop)
    return body


def from_anthropic_response(data: dict[str, Any], model: str) -> dict[str, Any]:
    text = "".join(b.get("text", "") for b in data.get("content", []) if b.get("type") == "text")
    usage = data.get("usage") or {}
    prompt, completion = usage.get("input_tokens", 0), usage.get("output_tokens", 0)
    return {
        "id": f"chatcmpl-{data.get('id', uuid.uuid4().hex)}",
        "object": "chat.completion",
        "created": int(time.time()),
        "model": model,
        "choices": [
            {
                "index": 0,
                "message": {"role": "assistant", "content": text},
                "finish_reason": STOP_MAP.get(data.get("stop_reason"), "stop"),
            }
        ],
        "usage": {"prompt_tokens": prompt, "completion_tokens": completion, "total_tokens": prompt + completion},
    }


class AnthropicProvider(Provider):
    kind = "anthropic"

    def __init__(
        self,
        name: str,
        *,
        base_url: str = "https://api.anthropic.com",
        api_key: str | None = None,
        timeout_s: float = 60.0,
        default_max_tokens: int = 1024,
        client: httpx.AsyncClient | None = None,
    ) -> None:
        super().__init__(name)
        self.base_url = base_url.rstrip("/")
        self._api_key = api_key
        self._default_max_tokens = default_max_tokens
        self._client = client or httpx.AsyncClient(timeout=httpx.Timeout(timeout_s, connect=5.0))

    @property
    def available(self) -> bool:
        return bool(self._api_key)

    def _headers(self) -> dict[str, str]:
        return {
            "x-api-key": self._api_key or "",
            "anthropic-version": "2023-06-01",
            "content-type": "application/json",
        }

    async def chat(self, payload: dict[str, Any], model: str) -> dict[str, Any]:
        body = to_anthropic_payload(payload, model, self._default_max_tokens)
        try:
            resp = await self._client.post(f"{self.base_url}/v1/messages", json=body, headers=self._headers())
        except httpx.HTTPError as exc:
            raise map_httpx_error(exc) from exc
        if resp.status_code >= 400:
            raise classify_http_error(resp.status_code, resp.text)
        try:
            return from_anthropic_response(resp.json(), model)
        except ValueError as exc:
            raise ProviderError("upstream returned invalid JSON", retryable=True, reason="bad_response") from exc

    async def chat_stream(self, payload: dict[str, Any], model: str) -> AsyncIterator[dict[str, Any]]:
        body = to_anthropic_payload(payload, model, self._default_max_tokens)
        body["stream"] = True
        cid, created = f"chatcmpl-{uuid.uuid4().hex}", int(time.time())
        prompt_tokens = completion_tokens = 0
        finish = "stop"
        sent_role = False
        try:
            async with self._client.stream(
                "POST", f"{self.base_url}/v1/messages", json=body, headers=self._headers()
            ) as resp:
                if resp.status_code >= 400:
                    await resp.aread()
                    raise classify_http_error(resp.status_code, resp.text)
                async for event, data in iter_sse(resp):
                    obj = json.loads(data)
                    kind = obj.get("type") or event
                    if kind == "message_start":
                        prompt_tokens = (obj.get("message", {}).get("usage") or {}).get("input_tokens", 0)
                    elif kind == "content_block_delta" and (obj.get("delta") or {}).get("type") == "text_delta":
                        delta: dict[str, Any] = {"content": obj["delta"]["text"]}
                        if not sent_role:  # role rides on the first content chunk, so fallback stays possible
                            delta["role"] = "assistant"
                            sent_role = True
                        yield make_chunk(cid, model, created, delta=delta)
                    elif kind == "message_delta":
                        finish = STOP_MAP.get((obj.get("delta") or {}).get("stop_reason"), "stop")
                        completion_tokens = (obj.get("usage") or {}).get("output_tokens", completion_tokens)
                    elif kind == "error":
                        message = (obj.get("error") or {}).get("message", "upstream stream error")
                        raise ProviderError(message, retryable=True, reason="stream_error")
                    elif kind == "message_stop":
                        break
        except httpx.HTTPError as exc:
            raise map_httpx_error(exc) from exc
        except ValueError as exc:
            raise ProviderError("invalid JSON in upstream stream", reason="bad_response") from exc
        if not sent_role:
            yield make_chunk(cid, model, created, delta={"role": "assistant", "content": ""})
        yield make_chunk(cid, model, created, finish_reason=finish)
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

    async def aclose(self) -> None:
        await self._client.aclose()
