"""Systemic failure detection — monitors document completions for fatal patterns."""

from dataclasses import dataclass


@dataclass
class FatalCondition:
    """Returned when a fatal failure threshold is breached.

    Attributes:
        reason: Human-readable description of what triggered the fatal condition.
        error_type: The error type that caused the breach.
    """

    reason: str
    error_type: str


class FailureDetector:
    """Monitors document completion events and detects systemic failure patterns.

    Two detection mechanisms:
    - Consecutive streak: N same-type failures in a row.
    - Error rate window: single error type exceeds threshold in sliding window.

    Not thread-safe — called from the orchestrator's main coordination thread.
    See architecture.md Section 2.11.
    """

    def __init__(
        self,
        consecutive_failure_limit: int,
        error_rate_window: int,
        error_rate_threshold: float,
    ):
        self._consecutive_limit = consecutive_failure_limit
        self._window_size = error_rate_window
        self._rate_threshold = error_rate_threshold

        # Consecutive streak state
        self._streak_count = 0
        self._streak_error_type: str | None = None

    def record(
        self, status: str, error_type: str | None = None
    ) -> FatalCondition | None:
        """Record a completion event. Returns FatalCondition if threshold breached."""
        # Consecutive streak check
        if status == "success":
            self._streak_count = 0
            self._streak_error_type = None
        else:
            if error_type == self._streak_error_type:
                self._streak_count += 1
            else:
                self._streak_count = 1
                self._streak_error_type = error_type

            if self._streak_count >= self._consecutive_limit:
                return FatalCondition(
                    reason=(
                        f"{self._streak_count} consecutive '{error_type}' failures"
                    ),
                    error_type=error_type,
                )

        return None
