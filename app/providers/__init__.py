from __future__ import annotations

import logging
import os
from typing import Any, Mapping

from .anthropic import AnthropicProvider
from .base import Provider, ProviderError
from .mock import MockProvider
from .openai_compat import OpenAICompatProvider

log = logging.getLogger("llm_gateway")
__all__ = ["Provider", "ProviderError", "build_providers"]


def build_providers(configs: Mapping[str, Any], env: Mapping[str, str] | None = None) -> dict[str, Provider]:
    env = os.environ if env is None else env
    providers: dict[str, Provider] = {}
    for name, pc in configs.items():
        key = env.get(pc.api_key_env) if pc.api_key_env else None
        if pc.type == "openai":
            provider: Provider = OpenAICompatProvider(
                name, kind="openai", base_url=pc.base_url or "https://api.openai.com/v1", api_key=key, timeout_s=pc.timeout_s
            )
        elif pc.type == "ollama":
            provider = OpenAICompatProvider(
                name,
                kind="ollama",
                base_url=pc.base_url or "http://localhost:11434/v1",
                api_key=key,
                requires_key=False,
                timeout_s=pc.timeout_s,
            )
        elif pc.type == "anthropic":
            provider = AnthropicProvider(
                name,
                base_url=pc.base_url or "https://api.anthropic.com",
                api_key=key,
                timeout_s=pc.timeout_s,
                default_max_tokens=pc.default_max_tokens,
            )
        elif pc.type == "mock":
            provider = MockProvider(name, failure_rate=pc.failure_rate, latency_ms=pc.latency_ms)
        else:  # pragma: no cover - config validation prevents this
            raise ValueError(f"unknown provider type {pc.type!r}")
        if not provider.available:
            log.warning("provider '%s' has no API key (%s); its routes will be skipped", name, pc.api_key_env)
        providers[name] = provider
    return providers
