"""Process-level settings, read from environment variables."""
from __future__ import annotations

import os
from dataclasses import dataclass


def _flag(name: str, default: bool) -> bool:
    raw = os.getenv(name)
    return default if raw is None else raw.strip().lower() in {"1", "true", "yes", "on"}


@dataclass(frozen=True)
class Settings:
    config_path: str = "config/gateway.yaml"
    store: str = "memory"  # "redis" | "memory"
    redis_url: str = "redis://localhost:6379/0"
    admin_api_key: str | None = None
    fail_open: bool = True  # if Redis is down: allow traffic (True) or return 503 (False)
    log_level: str = "INFO"
    otel_enabled: bool = False
    otel_endpoint: str = "http://localhost:4318"
    service_name: str = "llm-gateway"

    @classmethod
    def from_env(cls) -> "Settings":
        redis_url = os.getenv("REDIS_URL")
        return cls(
            config_path=os.getenv("GATEWAY_CONFIG", "config/gateway.yaml"),
            store=os.getenv("STORE") or ("redis" if redis_url else "memory"),
            redis_url=redis_url or "redis://localhost:6379/0",
            admin_api_key=os.getenv("ADMIN_API_KEY") or None,
            fail_open=_flag("FAIL_OPEN", True),
            log_level=os.getenv("LOG_LEVEL", "INFO").upper(),
            otel_enabled=_flag("OTEL_ENABLED", False),
            otel_endpoint=os.getenv("OTEL_EXPORTER_OTLP_ENDPOINT", "http://localhost:4318"),
            service_name=os.getenv("OTEL_SERVICE_NAME", "llm-gateway"),
        )
