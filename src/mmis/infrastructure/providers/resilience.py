"""Bounded synchronous resilience primitives, scoped to one process."""

from collections.abc import Callable
from dataclasses import dataclass
from math import isfinite
from threading import Lock
from time import monotonic, sleep


class TemporaryProviderError(RuntimeError):
    """Failure eligible for retry or fallback."""


class CircuitOpen(TemporaryProviderError):
    pass


class QuotaExceeded(TemporaryProviderError):
    pass


class ProviderResponseError(RuntimeError):
    """Permanent or invalid response; do not retry silently."""


@dataclass(frozen=True)
class RetryPolicy:
    attempts: int = 3
    base_delay: float = 0.5
    max_delay: float = 10.0

    def __post_init__(self) -> None:
        if not 1 <= self.attempts <= 10:
            raise ValueError("Invalid retry attempts")
        if not all(isfinite(x) for x in (self.base_delay, self.max_delay)):
            raise ValueError("Nonfinite delay")
        if not 0 <= self.base_delay <= self.max_delay:
            raise ValueError("Invalid retry delay")

    def delay(self, attempt: int) -> float:
        return min(self.max_delay, self.base_delay * 2 ** (attempt - 1))


class RateLimiter:
    """Fixed rolling window, nonblocking, counts every attempted request."""

    def __init__(self, limit: int, window: float, clock: Callable[[], float] = monotonic):
        if limit < 1 or not isfinite(window) or window <= 0:
            raise ValueError("Invalid rate limit")
        self.limit = limit
        self.window = window
        self.clock = clock
        self.times: list[float] = []
        self.lock = Lock()

    def acquire(self) -> None:
        with self.lock:
            now = self.clock()
            self.times = [t for t in self.times if now - t < self.window]
            if len(self.times) >= self.limit:
                raise QuotaExceeded("Local request quota exhausted")
            self.times.append(now)


class CircuitBreaker:
    """Single synchronous caller; one probe after cooldown."""

    def __init__(
        self, threshold: int = 3, cooldown: float = 30.0, clock: Callable[[], float] = monotonic
    ):
        if threshold < 1 or not isfinite(cooldown) or cooldown <= 0:
            raise ValueError("Invalid circuit policy")
        self.threshold = threshold
        self.cooldown = cooldown
        self.clock = clock
        self.failures = 0
        self.opened_at: float | None = None
        self.probing = False

    @property
    def state(self) -> str:
        if self.opened_at is None:
            return "closed"
        if self.clock() - self.opened_at >= self.cooldown:
            return "half_open"
        return "open"

    def before(self) -> None:
        if self.state == "open" or self.probing:
            raise CircuitOpen("Provider circuit unavailable")
        self.probing = self.state == "half_open"

    def success(self) -> None:
        self.failures = 0
        self.opened_at = None
        self.probing = False

    def failure(self) -> None:
        self.failures += 1
        if self.probing or self.failures >= self.threshold:
            self.opened_at = self.clock()
        self.probing = False

    def neutral(self) -> None:
        self.probing = False


@dataclass
class ProviderMetrics:
    requests: int = 0
    retries: int = 0
    successes: int = 0
    failures: int = 0
    elapsed_ms: float = 0.0


class ResilientCall:
    def __init__(
        self,
        limiter: RateLimiter,
        breaker: CircuitBreaker,
        policy: RetryPolicy = RetryPolicy(),
        pause: Callable[[float], None] = sleep,
        clock: Callable[[], float] = monotonic,
    ):
        self.limiter = limiter
        self.breaker = breaker
        self.policy = policy
        self.pause = pause
        self.clock = clock
        self.metrics = ProviderMetrics()

    def run(self, operation: Callable[[], bytes]) -> bytes:
        self.breaker.before()
        started = self.clock()
        try:
            for attempt in range(1, self.policy.attempts + 1):
                self.limiter.acquire()
                self.metrics.requests += 1
                if attempt > 1:
                    self.metrics.retries += 1
                try:
                    result = operation()
                except (QuotaExceeded, CircuitOpen):
                    raise
                except TemporaryProviderError:
                    if attempt == self.policy.attempts:
                        raise
                    self.pause(self.policy.delay(attempt))
                else:
                    self.breaker.success()
                    self.metrics.successes += 1
                    return result
            raise RuntimeError("Unreachable retry state")
        except (QuotaExceeded, CircuitOpen):
            self.breaker.neutral()
            self.metrics.failures += 1
            raise
        except TemporaryProviderError:
            self.breaker.failure()
            self.metrics.failures += 1
            raise
        except Exception:
            self.breaker.neutral()
            self.metrics.failures += 1
            raise
        finally:
            self.metrics.elapsed_ms += (self.clock() - started) * 1000
