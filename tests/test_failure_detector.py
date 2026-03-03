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
