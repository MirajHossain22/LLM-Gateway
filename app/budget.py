"""Per-team spend tracking (USD) with daily and monthly windows."""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Callable


class MemoryBudgetStore:
    def __init__(self) -> None:
        self._values: dict[str, float] = {}

    async def incr(self, key: str, amount: float, ttl_s: int) -> float:
        self._values[key] = self._values.get(key, 0.0) + amount
        return self._values[key]

    async def get(self, key: str) -> float:
        return self._values.get(key, 0.0)


class RedisBudgetStore:
    def __init__(self, client: Any) -> None:
        self._r = client

    async def incr(self, key: str, amount: float, ttl_s: int) -> float:
        pipe = self._r.pipeline(transaction=True)
        pipe.incrbyfloat(key, amount)
        pipe.expire(key, ttl_s)
        value, _ = await pipe.execute()
        return float(value)

    async def get(self, key: str) -> float:
        raw = await self._r.get(key)
        return float(raw) if raw else 0.0


class BudgetTracker:
    """Soft caps: checked before a request, charged after it. Concurrent requests can overshoot slightly."""

    def __init__(self, store: Any, now: Callable[[], datetime] | None = None) -> None:
        self._store = store
        self._now = now or (lambda: datetime.now(timezone.utc))

    def _keys(self, team: str) -> tuple[str, str]:
        t = self._now()
        return f"budget:{team}:d:{t:%Y%m%d}", f"budget:{team}:m:{t:%Y%m}"

    async def usage(self, team: str) -> dict[str, float]:
        day, month = self._keys(team)
        return {"daily_usd": await self._store.get(day), "monthly_usd": await self._store.get(month)}

    async def exceeded(self, team: Any) -> str | None:
        """Return "daily" / "monthly" if the team is over budget, else None."""
        limits = team.budget
        if limits.daily_usd is None and limits.monthly_usd is None:
            return None
        used = await self.usage(team.name)
        if limits.daily_usd is not None and used["daily_usd"] >= limits.daily_usd:
            return "daily"
        if limits.monthly_usd is not None and used["monthly_usd"] >= limits.monthly_usd:
            return "monthly"
        return None

    async def record(self, team: str, cost_usd: float) -> None:
        if cost_usd <= 0:
            return
        day, month = self._keys(team)
        await self._store.incr(day, cost_usd, 2 * 86400)
        await self._store.incr(month, cost_usd, 35 * 86400)
