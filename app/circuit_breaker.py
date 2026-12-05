"""Per-provider circuit breaker: CLOSED -> OPEN -> HALF_OPEN -> CLOSED."""
from __future__ import annotations

import time
from enum import IntEnum
from typing import Callable


class State(IntEnum):
    CLOSED = 0
    HALF_OPEN = 1
    OPEN = 2


class CircuitBreaker:
    """Opens after N consecutive failures; after a cool-down lets ONE probe through."""

    def __init__(
        self,
        failure_threshold: int = 5,
        recovery_s: float = 30.0,
        clock: Callable[[], float] = time.monotonic,
    ) -> None:
        self.failure_threshold = failure_threshold
        self.recovery_s = recovery_s
        self._clock = clock
        self._state = State.CLOSED
        self._failures = 0
        self._opened_at = 0.0
        self._probe_in_flight = False

    @property
    def state(self) -> State:
        if self._state is State.OPEN and self._clock() - self._opened_at >= self.recovery_s:
            self._state = State.HALF_OPEN
            self._probe_in_flight = False
        return self._state

    def allow(self) -> bool:
        state = self.state
        if state is State.CLOSED:
            return True
        if state is State.OPEN:
            return False
        if self._probe_in_flight:  # HALF_OPEN: only one probe at a time
            return False
        self._probe_in_flight = True
        return True

    def record_success(self) -> None:
        self._state = State.CLOSED
        self._failures = 0
        self._probe_in_flight = False

    def record_failure(self) -> None:
        if self.state is State.HALF_OPEN:
            self._trip()
            return
        self._failures += 1
        if self._failures >= self.failure_threshold:
            self._trip()

    def _trip(self) -> None:
        self._state = State.OPEN
        self._opened_at = self._clock()
        self._probe_in_flight = False
