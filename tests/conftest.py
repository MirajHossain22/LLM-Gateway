import copy

import pytest
from fastapi.testclient import TestClient

from app.config import GatewayConfig
from app.main import create_app
from app.settings import Settings


@pytest.fixture
def anyio_backend():
    return "asyncio"


BASE_CFG = {
    "providers": {
        "mock-a": {"type": "mock", "latency_ms": 0},
        "mock-b": {"type": "mock", "latency_ms": 0},
    },
    "models": {
        "demo": {"routes": [{"provider": "mock-a", "model": "m"}, {"provider": "mock-b", "model": "m"}]},
        "solo": {"routes": [{"provider": "mock-a", "model": "m"}]},
    },
    # every token costs $1, so a single request blows through any small budget
    "pricing": {"mock-a/*": {"input_per_mtok": 1_000_000, "output_per_mtok": 1_000_000}},
    "resilience": {
        "max_attempts_per_route": 2,
        "backoff_base_s": 0,
        "backoff_max_s": 0,
        "breaker_failure_threshold": 2,
        "breaker_recovery_s": 30,
    },
    "teams": [
        {"name": "main", "api_key_env": "TEST_MAIN_KEY", "rate_limit": {"requests_per_minute": 600, "burst": 100}},
        {
            "name": "tiny",
            "api_key_env": "TEST_TINY_KEY",
            "rate_limit": {"requests_per_minute": 60, "burst": 2},
            "allowed_models": ["solo"],
        },
        {"name": "broke", "api_key_env": "TEST_BROKE_KEY", "budget": {"daily_usd": 0.5}},
    ],
}

ADMIN = {"Authorization": "Bearer admin-key"}


def auth(key: str = "sk-main") -> dict:
    return {"Authorization": f"Bearer {key}"}


def chat_body(model: str = "demo", stream: bool = False, text: str = "hello") -> dict:
    return {"model": model, "stream": stream, "messages": [{"role": "user", "content": text}]}


@pytest.fixture
def make_client(monkeypatch):
    for name, value in {"TEST_MAIN_KEY": "sk-main", "TEST_TINY_KEY": "sk-tiny", "TEST_BROKE_KEY": "sk-broke"}.items():
        monkeypatch.setenv(name, value)
    opened = []

    def _make(**overrides):
        cfg = copy.deepcopy(BASE_CFG)
        cfg.update(overrides)
        app = create_app(Settings(store="memory", admin_api_key="admin-key"), GatewayConfig.model_validate(cfg))
        client = TestClient(app)
        client.__enter__()  # runs the lifespan (builds the gateway)
        opened.append(client)
        return client

    yield _make
    for client in opened:
        client.__exit__(None, None, None)


@pytest.fixture
def client(make_client):
    return make_client()
