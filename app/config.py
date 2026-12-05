"""YAML gateway config, validated with pydantic."""
from __future__ import annotations

from typing import Literal

import yaml
from pydantic import BaseModel, Field, model_validator


class ProviderConfig(BaseModel):
    type: Literal["openai", "ollama", "anthropic", "mock"]
    base_url: str | None = None
    api_key_env: str | None = None
    timeout_s: float = 60.0
    default_max_tokens: int = 1024  # anthropic requires max_tokens
    # mock-only knobs (for demos and tests)
    failure_rate: float = Field(default=0.0, ge=0.0, le=1.0)
    latency_ms: int = Field(default=50, ge=0)


class RouteConfig(BaseModel):
    provider: str
    model: str


class VirtualModel(BaseModel):
    routes: list[RouteConfig] = Field(min_length=1)


class RateLimitConfig(BaseModel):
    requests_per_minute: int = Field(default=60, gt=0)
    burst: int | None = Field(default=None, gt=0)


class BudgetConfig(BaseModel):
    daily_usd: float | None = Field(default=None, gt=0)
    monthly_usd: float | None = Field(default=None, gt=0)


class TeamConfig(BaseModel):
    name: str
    api_key_env: str
    rate_limit: RateLimitConfig = Field(default_factory=RateLimitConfig)
    budget: BudgetConfig = Field(default_factory=BudgetConfig)
    allowed_models: list[str] = Field(default_factory=lambda: ["*"])


class PriceConfig(BaseModel):
    input_per_mtok: float = 0.0
    output_per_mtok: float = 0.0


class ResilienceConfig(BaseModel):
    max_attempts_per_route: int = Field(default=2, ge=1)
    backoff_base_s: float = Field(default=0.2, ge=0)
    backoff_max_s: float = Field(default=2.0, ge=0)
    breaker_failure_threshold: int = Field(default=5, ge=1)
    breaker_recovery_s: float = Field(default=30.0, gt=0)


class GatewayConfig(BaseModel):
    providers: dict[str, ProviderConfig]
    models: dict[str, VirtualModel]
    teams: list[TeamConfig]
    pricing: dict[str, PriceConfig] = Field(default_factory=dict)
    resilience: ResilienceConfig = Field(default_factory=ResilienceConfig)

    @model_validator(mode="after")
    def _check_references(self) -> "GatewayConfig":
        for name, vm in self.models.items():
            for route in vm.routes:
                if route.provider not in self.providers:
                    raise ValueError(f"model '{name}' references unknown provider '{route.provider}'")
        names = [t.name for t in self.teams]
        if len(names) != len(set(names)):
            raise ValueError("team names must be unique")
        return self


def load_config(path: str) -> GatewayConfig:
    with open(path, "r", encoding="utf-8") as fh:
        raw = yaml.safe_load(fh)
    return GatewayConfig.model_validate(raw)
