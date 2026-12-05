"""Cost estimation from a config-driven price table (USD per 1M tokens)."""
from __future__ import annotations

from typing import Any, Mapping


def price_for(pricing: Mapping[str, Any], provider: str, model: str) -> Any | None:
    exact = pricing.get(f"{provider}/{model}")
    if exact is not None:
        return exact
    return pricing.get(f"{provider}/*")


def compute_cost(
    pricing: Mapping[str, Any], provider: str, model: str, prompt_tokens: int, completion_tokens: int
) -> float:
    price = price_for(pricing, provider, model)
    if price is None:
        return 0.0
    return (prompt_tokens * price.input_per_mtok + completion_tokens * price.output_per_mtok) / 1_000_000
