"""Token bucket rate limiter for RPM throttling."""

import threading
import time


class RateLimiter:
    """Thread-safe token bucket rate limiter.

    RPM of 0 disables limiting. Uses lazy refill — tokens are recalculated
    from elapsed time on each acquire() call, no background thread.

    See architecture.md Section 2.2.
    """

    def __init__(self, requests_per_minute: int):
        self._rpm = requests_per_minute
        self._lock = threading.Lock()
        self._tokens = float(requests_per_minute)
        self._last_refill = time.monotonic()

    def acquire(self) -> None:
        """Block until a token is available, then consume one.

        When RPM is 0, returns immediately (no-op).
        """
        if self._rpm == 0:
            return

        while True:
            with self._lock:
                now = time.monotonic()
                elapsed = now - self._last_refill
                self._tokens = min(
                    float(self._rpm),
                    self._tokens + elapsed * (self._rpm / 60.0),
                )
                self._last_refill = now

                if self._tokens >= 1.0:
                    self._tokens -= 1.0
                    return

            time.sleep(0.01)
