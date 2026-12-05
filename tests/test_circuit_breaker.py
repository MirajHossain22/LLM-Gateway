from app.circuit_breaker import CircuitBreaker, State


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


def test_opens_after_threshold_and_blocks_calls():
    cb = CircuitBreaker(3, 10, Clock())
    cb.record_failure()
    cb.record_failure()
    assert cb.state is State.CLOSED and cb.allow()
    cb.record_failure()
    assert cb.state is State.OPEN
    assert not cb.allow()


def test_success_resets_the_failure_count():
    cb = CircuitBreaker(2, 10, Clock())
    cb.record_failure()
    cb.record_success()
    cb.record_failure()
    assert cb.state is State.CLOSED


def test_half_open_allows_exactly_one_probe_then_closes_on_success():
    clock = Clock()
    cb = CircuitBreaker(1, 10, clock)
    cb.record_failure()
    assert not cb.allow()
    clock.t = 10
    assert cb.state is State.HALF_OPEN
    assert cb.allow()  # the probe
    assert not cb.allow()  # no second probe while the first is in flight
    cb.record_success()
    assert cb.state is State.CLOSED and cb.allow()


def test_failed_probe_reopens_the_circuit():
    clock = Clock()
    cb = CircuitBreaker(1, 10, clock)
    cb.record_failure()
    clock.t = 10
    assert cb.allow()
    cb.record_failure()
    assert cb.state is State.OPEN
    assert not cb.allow()
    clock.t = 19
    assert cb.state is State.OPEN  # the cool-down restarted at t=10
    clock.t = 20
    assert cb.state is State.HALF_OPEN
