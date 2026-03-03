"""Tests for the FailureDetector component."""

from custom_analyser.failure_detector import FailureDetector, FatalCondition


class TestConsecutiveStreak:
    """Consecutive same-type failure detection."""

    def test_successes_never_trigger_fatal(self):
        detector = FailureDetector(
            consecutive_failure_limit=3,
            error_rate_window=100,
            error_rate_threshold=0.5,
        )
        for _ in range(100):
            result = detector.record("success")
        assert result is None

    def test_consecutive_same_type_triggers_at_limit(self):
        detector = FailureDetector(
            consecutive_failure_limit=3,
            error_rate_window=100,
            error_rate_threshold=0.5,
        )
        assert detector.record("error", "timeout") is None
        assert detector.record("error", "timeout") is None
        result = detector.record("error", "timeout")
        assert isinstance(result, FatalCondition)
        assert result.error_type == "timeout"
        assert "3" in result.reason
        assert "timeout" in result.reason

    def test_different_error_type_resets_streak(self):
        detector = FailureDetector(
            consecutive_failure_limit=3,
            error_rate_window=100,
            error_rate_threshold=0.5,
        )
        detector.record("error", "timeout")
        detector.record("error", "timeout")
        # Different type resets
        detector.record("error", "api_error")
        detector.record("error", "api_error")
        result = detector.record("error", "api_error")
        assert isinstance(result, FatalCondition)
        assert result.error_type == "api_error"

    def test_success_resets_streak(self):
        detector = FailureDetector(
            consecutive_failure_limit=3,
            error_rate_window=100,
            error_rate_threshold=0.5,
        )
        detector.record("error", "timeout")
        detector.record("error", "timeout")
        detector.record("success")  # resets
        detector.record("error", "timeout")
        result = detector.record("error", "timeout")
        assert result is None  # only 2 in new streak

    def test_below_limit_does_not_trigger(self):
        detector = FailureDetector(
            consecutive_failure_limit=5,
            error_rate_window=100,
            error_rate_threshold=0.5,
        )
        for _ in range(4):
            result = detector.record("error", "rate_limit")
        assert result is None


class TestErrorRateWindow:
    """Error rate sliding window detection."""

    def test_rate_triggers_when_threshold_exceeded(self):
        """16 timeouts out of 30 completions = 53% > 50% threshold -> fatal."""
        detector = FailureDetector(
            consecutive_failure_limit=100,  # high to not interfere
            error_rate_window=30,
            error_rate_threshold=0.5,
        )
        # 14 successes first
        for _ in range(14):
            assert detector.record("success") is None
        # 15 timeouts — window not full yet (29 events), no evaluation
        for _ in range(15):
            assert detector.record("error", "timeout") is None
        # 16th timeout fills window (30 events). 16/30 = 53% > 50%.
        result = detector.record("error", "timeout")
        assert isinstance(result, FatalCondition)
        assert result.error_type == "timeout"

    def test_no_evaluation_before_window_full(self):
        """Even 100% errors don't trigger if window isn't full."""
        detector = FailureDetector(
            consecutive_failure_limit=100,
            error_rate_window=30,
            error_rate_threshold=0.5,
        )
        # 29 events, all errors — but window needs 30 to evaluate
        for i in range(29):
            # Alternate error types to avoid consecutive limit
            error_type = "timeout" if i % 2 == 0 else "api_error"
            result = detector.record("error", error_type)
        assert result is None

    def test_at_threshold_does_not_trigger(self):
        """15/30 = 50% = threshold exactly -> no trigger (must exceed, not equal)."""
        detector = FailureDetector(
            consecutive_failure_limit=100,
            error_rate_window=30,
            error_rate_threshold=0.5,
        )
        for _ in range(15):
            detector.record("success")
        for _ in range(15):
            result = detector.record("error", "timeout")
        # 15/30 = 0.5, not > 0.5
        assert result is None

    def test_sliding_window_evicts_old_events(self):
        """Old events falling off the window can bring the rate below threshold."""
        detector = FailureDetector(
            consecutive_failure_limit=100,
            error_rate_window=10,
            error_rate_threshold=0.5,
        )
        # Fill window with 10 timeouts -> 10/10 = 100%
        for _ in range(10):
            detector.record("error", "timeout")

        # Now add 6 successes — these evict 6 old timeouts.
        # Window becomes: 4 timeouts + 6 successes -> 4/10 = 40% < 50%.
        for _ in range(6):
            result = detector.record("success")
        assert result is None

    def test_per_type_counting(self):
        """Multiple error types each tracked separately. Only the dominant one triggers."""
        detector = FailureDetector(
            consecutive_failure_limit=100,
            error_rate_window=10,
            error_rate_threshold=0.5,
        )
        # 3 different error types, 3 each + 1 success = 10 events
        # No single type > 50%
        for _ in range(3):
            detector.record("error", "timeout")
        for _ in range(3):
            detector.record("error", "api_error")
        for _ in range(3):
            detector.record("error", "rate_limit")
        result = detector.record("success")
        assert result is None
