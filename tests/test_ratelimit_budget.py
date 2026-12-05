import os
import uuid
from datetime import datetime, timezone
from types import SimpleNamespace

import pytest

from app.budget import BudgetTracker, MemoryBudgetStore
from app.ratelimit import MemoryTokenBucket, RedisTokenBucket


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


@pytest.mark.anyio
async def test_burst_then_reject_then_refill():
    clock = Clock()
    bucket = MemoryTokenBucket(clock)
    results = [await bucket.acquire("k", capacity=3, refill_per_s=1.0) for _ in range(4)]
    assert [r.allowed for r in results] == [True, True, True, False]
    assert results[-1].retry_after_s == pytest.approx(1.0)
    clock.t = 1.0  # one token refilled
    assert (await bucket.acquire("k", 3, 1.0)).allowed
    assert not (await bucket.acquire("k", 3, 1.0)).allowed


@pytest.mark.anyio
async def test_buckets_are_independent_per_key():
    bucket = MemoryTokenBucket(Clock())
    assert (await bucket.acquire("a", 1, 1.0)).allowed
    assert not (await bucket.acquire("a", 1, 1.0)).allowed
    assert (await bucket.acquire("b", 1, 1.0)).allowed


@pytest.mark.anyio
async def test_refill_never_exceeds_capacity():
    clock = Clock()
    bucket = MemoryTokenBucket(clock)
    await bucket.acquire("k", 2, 1.0)
    clock.t = 1000
    results = [await bucket.acquire("k", 2, 1.0) for _ in range(3)]
    assert [r.allowed for r in results] == [True, True, False]


def _team(daily=None, monthly=None):
    return SimpleNamespace(name="t", budget=SimpleNamespace(daily_usd=daily, monthly_usd=monthly))


@pytest.mark.anyio
async def test_budget_daily_cap_and_day_rollover():
    now = {"t": datetime(2026, 12, 6, 12, tzinfo=timezone.utc)}
    tracker = BudgetTracker(MemoryBudgetStore(), now=lambda: now["t"])
    team = _team(daily=1.0)
    assert await tracker.exceeded(team) is None
    await tracker.record("t", 0.6)
    assert await tracker.exceeded(team) is None
    await tracker.record("t", 0.5)
    assert await tracker.exceeded(team) == "daily"
    now["t"] = datetime(2026, 12, 7, 0, 1, tzinfo=timezone.utc)  # next UTC day
    assert await tracker.exceeded(team) is None


@pytest.mark.anyio
async def test_budget_monthly_cap_survives_day_rollover():
    now = {"t": datetime(2026, 12, 6, tzinfo=timezone.utc)}
    tracker = BudgetTracker(MemoryBudgetStore(), now=lambda: now["t"])
    team = _team(daily=10.0, monthly=1.0)
    await tracker.record("t", 1.0)
    now["t"] = datetime(2026, 12, 7, tzinfo=timezone.utc)
    assert await tracker.exceeded(team) == "monthly"
    assert await tracker.exceeded(_team()) is None  # no limits configured


@pytest.mark.skipif(not os.getenv("REDIS_URL"), reason="needs a running Redis (set REDIS_URL)")
@pytest.mark.anyio
async def test_redis_token_bucket_lua():
    import redis.asyncio as aioredis

    client = aioredis.from_url(os.environ["REDIS_URL"], decode_responses=True)
    key = f"test:rl:{uuid.uuid4().hex}"
    try:
        limiter = RedisTokenBucket(client)
        results = [await limiter.acquire(key, 3, 0.5) for _ in range(4)]
        assert [r.allowed for r in results] == [True, True, True, False]
        assert results[-1].retry_after_s > 0
    finally:
        await client.delete(key)
        await client.aclose()
