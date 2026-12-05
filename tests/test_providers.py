import json

import httpx
import pytest

from app.providers.anthropic import AnthropicProvider, to_anthropic_payload
from app.providers.base import ProviderError, classify_http_error
from app.providers.openai_compat import OpenAICompatProvider


def anthropic(handler, **kw):
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return AnthropicProvider("anthropic", api_key="test-key", client=client, **kw)


def openai(handler, **kw):
    client = httpx.AsyncClient(transport=httpx.MockTransport(handler))
    return OpenAICompatProvider("openai", base_url="https://example.test/v1", api_key="k", client=client, **kw)


def test_error_classification():
    assert classify_http_error(400, "x").fallback is False
    assert classify_http_error(401, "x").fallback is True
    assert classify_http_error(429, "x").retryable is False and classify_http_error(429, "x").fallback is True
    assert classify_http_error(503, "x").retryable is True


def test_anthropic_payload_translation():
    body = to_anthropic_payload(
        {"messages": [{"role": "system", "content": "be brief"}, {"role": "user", "content": [{"type": "text", "text": "hi"}]}],
         "temperature": 0.2, "stop": "END"},
        "claude-x", 512,
    )
    assert body["system"] == "be brief"
    assert body["messages"] == [{"role": "user", "content": "hi"}]
    assert body["max_tokens"] == 512 and body["temperature"] == 0.2 and body["stop_sequences"] == ["END"]


def test_anthropic_rejects_unknown_roles():
    with pytest.raises(ProviderError) as exc:
        to_anthropic_payload({"messages": [{"role": "tool", "content": "x"}]}, "m", 10)
    assert exc.value.fallback is False


@pytest.mark.anyio
async def test_anthropic_chat_round_trip():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        seen["url"] = str(request.url)
        seen["key"] = request.headers["x-api-key"]
        seen["version"] = request.headers["anthropic-version"]
        return httpx.Response(200, json={
            "id": "msg_1", "stop_reason": "max_tokens",
            "content": [{"type": "text", "text": "hi there"}],
            "usage": {"input_tokens": 5, "output_tokens": 3},
        })

    out = await anthropic(handler).chat({"messages": [{"role": "user", "content": "hello"}]}, "claude-x")
    assert seen["url"].endswith("/v1/messages") and seen["key"] == "test-key" and seen["version"]
    assert out["choices"][0]["message"]["content"] == "hi there"
    assert out["choices"][0]["finish_reason"] == "length"
    assert out["usage"] == {"prompt_tokens": 5, "completion_tokens": 3, "total_tokens": 8}


ANTHROPIC_SSE = (
    'event: message_start\ndata: {"type":"message_start","message":{"usage":{"input_tokens":7}}}\n\n'
    'event: content_block_delta\ndata: {"type":"content_block_delta","index":0,"delta":{"type":"text_delta","text":"Hel"}}\n\n'
    'event: content_block_delta\ndata: {"type":"content_block_delta","index":0,"delta":{"type":"text_delta","text":"lo"}}\n\n'
    'event: message_delta\ndata: {"type":"message_delta","delta":{"stop_reason":"end_turn"},"usage":{"output_tokens":2}}\n\n'
    'event: message_stop\ndata: {"type":"message_stop"}\n\n'
)


@pytest.mark.anyio
async def test_anthropic_stream_is_translated_to_openai_chunks():
    def handler(request):
        return httpx.Response(200, content=ANTHROPIC_SSE.encode(), headers={"content-type": "text/event-stream"})

    chunks = [c async for c in anthropic(handler).chat_stream({"messages": [{"role": "user", "content": "hi"}]}, "claude-x")]
    text = "".join((ch["delta"].get("content") or "") for c in chunks for ch in c["choices"])
    assert text == "Hello"
    assert chunks[0]["choices"][0]["delta"]["role"] == "assistant"
    assert chunks[-2]["choices"][0]["finish_reason"] == "stop"
    assert chunks[-1]["usage"] == {"prompt_tokens": 7, "completion_tokens": 2, "total_tokens": 9}


@pytest.mark.anyio
async def test_http_errors_become_classified_provider_errors():
    provider = anthropic(lambda request: httpx.Response(529, text="overloaded"))
    with pytest.raises(ProviderError) as exc:
        await provider.chat({"messages": [{"role": "user", "content": "x"}]}, "m")
    assert exc.value.retryable and exc.value.fallback

    provider = anthropic(lambda request: httpx.Response(400, text="bad"))
    with pytest.raises(ProviderError) as exc:
        await provider.chat({"messages": [{"role": "user", "content": "x"}]}, "m")
    assert exc.value.fallback is False


@pytest.mark.anyio
async def test_timeouts_are_retryable():
    def handler(request):
        raise httpx.ReadTimeout("slow", request=request)

    with pytest.raises(ProviderError) as exc:
        await openai(handler).chat({"messages": [{"role": "user", "content": "x"}]}, "m")
    assert exc.value.retryable and exc.value.reason == "timeout"


@pytest.mark.anyio
async def test_openai_compat_rewrites_model_and_streams():
    seen = {}

    def handler(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        seen.update(body=body, auth=request.headers["authorization"], url=str(request.url))
        sse = (
            'data: {"id":"1","choices":[{"index":0,"delta":{"content":"Hi"},"finish_reason":null}]}\n\n'
            'data: {"id":"1","choices":[],"usage":{"prompt_tokens":3,"completion_tokens":1,"total_tokens":4}}\n\n'
            "data: [DONE]\n\n"
        )
        return httpx.Response(200, content=sse.encode(), headers={"content-type": "text/event-stream"})

    provider = openai(handler)
    chunks = [c async for c in provider.chat_stream({"model": "smart", "messages": [{"role": "user", "content": "x"}]}, "gpt-test")]
    assert seen["body"]["model"] == "gpt-test" and seen["body"]["stream_options"] == {"include_usage": True}
    assert seen["auth"] == "Bearer k" and seen["url"].endswith("/v1/chat/completions")
    assert len(chunks) == 2 and chunks[-1]["usage"]["total_tokens"] == 4


def test_provider_without_key_is_unavailable():
    assert OpenAICompatProvider("o", base_url="http://x", api_key=None).available is False
    assert OpenAICompatProvider("ollama", base_url="http://x", requires_key=False).available is True
