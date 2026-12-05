"""Token-bucket rate limiting: Redis (atomic Lua, shared across replicas) or in-memory."""
from __future__ import annotations

import time
from dataclasses import dataclass
from typing import Any, Callable


@dataclass
class LimitResult:
    allowed: bool
    remaining: float
    retry_after_s: float


class MemoryTokenBucket:
    def __init__(self, clock: Callable[[], float] = time.monotonic) -> None:
        self._clock = clock
        self._state: dict[str, tuple[float, float]] = {}

    async def acquire(self, key: str, capacity: float, refill_per_s: float, cost: float = 1.0) -> LimitResult:
        now = self._clock()
        tokens, last = self._state.get(key, (float(capacity), now))
        tokens = min(float(capacity), tokens + max(0.0, now - last) * refill_per_s)
        if tokens >= cost:
            self._state[key] = (tokens - cost, now)
            return LimitResult(True, tokens - cost, 0.0)
        self._state[key] = (tokens, now)
        return LimitResult(False, tokens, (cost - tokens) / refill_per_s)


# Atomic refill + take. Uses the Redis server clock (TIME) so replicas can't disagree.
_LUA = """
local key = KEYS[1]
local capacity = tonumber(ARGV[1])
local rate = tonumber(ARGV[2])
local cost = tonumber(ARGV[3])
local t = redis.call('TIME')
local now = tonumber(t[1]) + tonumber(t[2]) / 1000000
local data = redis.call('HMGET', key, 'tokens', 'ts')
local tokens = tonumber(data[1])
local ts = tonumber(data[2])
if tokens == nil then tokens = capacity; ts = now end
tokens = math.min(capacity, tokens + math.max(0, now - ts) * rate)
local allowed = 0
local retry = 0
if tokens >= cost then
  tokens = tokens - cost
  allowed = 1
else
  retry = (cost - tokens) / rate
end
redis.call('HSET', key, 'tokens', tostring(tokens), 'ts', tostring(now))
redis.call('EXPIRE', key, math.ceil(capacity / rate) * 2 + 1)
return {allowed, tostring(tokens), tostring(retry)}
"""


class RedisTokenBucket:
    def __init__(self, client: Any) -> None:
        self._script = client.register_script(_LUA)

    async def acquire(self, key: str, capacity: float, refill_per_s: float, cost: float = 1.0) -> LimitResult:
        allowed, tokens, retry = await self._script(keys=[key], args=[capacity, refill_per_s, cost])
        return LimitResult(bool(int(allowed)), float(tokens), float(retry))
