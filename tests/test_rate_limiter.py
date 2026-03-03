"""Tests for RateLimiter — token bucket RPM throttling."""

import threading
import time

from custom_analyser.rate_limiter import RateLimiter


class TestRateLimiter:

    def test_disabled_when_rpm_zero(self):
        """RPM=0 means no limiting — acquire returns immediately."""
        limiter = RateLimiter(0)
        start = time.monotonic()
        for _ in range(100):
            limiter.acquire()
        elapsed = time.monotonic() - start
        assert elapsed < 0.1

    def test_burst_consumes_available_tokens(self):
        """Can make RPM requests immediately — bucket starts full."""
        limiter = RateLimiter(100)
        start = time.monotonic()
        for _ in range(100):
            limiter.acquire()
        elapsed = time.monotonic() - start
        assert elapsed < 0.5

    def test_blocks_after_burst_exhausted(self):
        """After exhausting burst capacity, acquire blocks until refill."""
        limiter = RateLimiter(600)  # 10 per second
        # Drain the bucket (600 iterations is fast — ~5ms)
        for _ in range(600):
            limiter.acquire()
        # Next call must wait for refill (~0.1s for 1 token at 10/sec)
        start = time.monotonic()
        limiter.acquire()
        elapsed = time.monotonic() - start
        assert elapsed > 0.05

    def test_concurrent_access_is_safe(self):
        """Multiple threads can call acquire without errors."""
        limiter = RateLimiter(10000)
        errors = []

        def worker():
            try:
                for _ in range(100):
                    limiter.acquire()
            except Exception as e:
                errors.append(e)

        threads = [threading.Thread(target=worker) for _ in range(10)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=10)
        assert not errors
