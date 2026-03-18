# Output & Monitoring Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use executing-plans to implement this plan task-by-task.

**Goal:** Build three independent leaf components — FailureDetector, ResultWriter, and ResultAggregator — that handle output writing, systemic failure detection, and post-processing aggregation.

**Architecture:** Three modules with no dependencies on each other. FailureDetector is a stateful class (sliding window + streak tracking). ResultWriter is a stateful class (manages paths, performs atomic disk writes). ResultAggregator is a single stateless function with private helpers. All consume Config values directly — no inter-component coupling.

**Tech Stack:** Python 3.11, pytest, `collections.deque` + `Counter` for FailureDetector, `os`/`json`/`pathlib` for ResultWriter, standard library for ResultAggregator.

---

### Task 1: FailureDetector — Consecutive Streak Detection

**Files:**
- Create: `custom_analyser/failure_detector.py`
- Create: `tests/test_failure_detector.py`

The FailureDetector monitors document completion events and detects systemic failure patterns. This task covers the consecutive streak mechanism and the `FatalCondition` dataclass.

Constructor: `FailureDetector(consecutive_failure_limit: int, error_rate_window: int, error_rate_threshold: float)`

`record(status: str, error_type: str | None = None) -> FatalCondition | None`

`FatalCondition` is a dataclass with `reason: str` and `error_type: str`.

Consecutive streak logic: track the current count and current error type. Reset on any success or different error type. Trigger when streak reaches `consecutive_failure_limit`.

- [x] **1.1: Write test — success resets, no fatal**

```python
# tests/test_failure_detector.py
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
```

- [x] **1.2: Run test to verify it fails**

Run: `pytest tests/test_failure_detector.py::TestConsecutiveStreak::test_successes_never_trigger_fatal -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'custom_analyser.failure_detector'`

- [x] **1.3: Create module with FatalCondition and FailureDetector skeleton**

```python
# custom_analyser/failure_detector.py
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
```

- [x] **1.4: Run test to verify it passes**

Run: `pytest tests/test_failure_detector.py::TestConsecutiveStreak::test_successes_never_trigger_fatal -v`
Expected: PASS

- [x] **1.5: Write test — streak triggers at exact limit**

Add to `TestConsecutiveStreak`:

```python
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
```

- [x] **1.6: Run test to verify it passes (already implemented)**

Run: `pytest tests/test_failure_detector.py::TestConsecutiveStreak::test_consecutive_same_type_triggers_at_limit -v`
Expected: PASS

- [x] **1.7: Write test — different error type resets streak**

Add to `TestConsecutiveStreak`:

```python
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
```

- [x] **1.8: Run test to verify it passes**

Run: `pytest tests/test_failure_detector.py::TestConsecutiveStreak::test_different_error_type_resets_streak -v`
Expected: PASS

- [x] **1.9: Write test — success mid-streak resets**

Add to `TestConsecutiveStreak`:

```python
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
```

- [x] **1.10: Run test to verify it passes**

Run: `pytest tests/test_failure_detector.py::TestConsecutiveStreak::test_success_resets_streak -v`
Expected: PASS

- [x] **1.11: Write test — below-limit streak does not trigger**

Add to `TestConsecutiveStreak`:

```python
    def test_below_limit_does_not_trigger(self):
        detector = FailureDetector(
            consecutive_failure_limit=5,
            error_rate_window=100,
            error_rate_threshold=0.5,
        )
        for _ in range(4):
            result = detector.record("error", "rate_limit")
        assert result is None
```

- [x] **1.12: Run test to verify it passes**

Run: `pytest tests/test_failure_detector.py::TestConsecutiveStreak::test_below_limit_does_not_trigger -v`
Expected: PASS

- [x] **1.13: Commit**
  ✓ Done as specified

```bash
git add custom_analyser/failure_detector.py tests/test_failure_detector.py
git commit -m "feat(failure_detector): consecutive streak detection"
```

---

### Task 2: FailureDetector — Error Rate Sliding Window

**Files:**
- Modify: `custom_analyser/failure_detector.py`
- Modify: `tests/test_failure_detector.py`

Adds the error rate sliding window mechanism. Uses `collections.deque(maxlen=W)` paired with `collections.Counter`. Before appending to a full deque, decrement the evicted item's count; then append and increment. Only evaluates threshold once the window has `error_rate_window` completions.

Either mechanism (consecutive or rate) triggering is sufficient to escalate to fatal.

- [x] **2.1: Write test — rate threshold triggers when window full and exceeded**

Add a new test class to `tests/test_failure_detector.py`:

```python
class TestErrorRateWindow:
    """Error rate sliding window detection."""

    def test_rate_triggers_when_threshold_exceeded(self):
        """16/30 = 53% > 50% threshold → fatal."""
        detector = FailureDetector(
            consecutive_failure_limit=100,  # high to not interfere
            error_rate_window=30,
            error_rate_threshold=0.5,
        )
        # Fill window: 14 successes, then 15 timeouts (no trigger yet for each),
        # then 1 more timeout to cross the threshold
        for _ in range(14):
            detector.record("success")
        for _ in range(15):
            result = detector.record("error", "timeout")
        assert result is None  # 15/29 is not evaluated (window not full)
        # 30th event fills window: 15/30 = 50% — NOT exceeded (needs >)
        result = detector.record("error", "timeout")
        # Whether 50% exactly triggers depends on > vs >=. The spec says
        # "exceeds this fraction" → strictly greater than.
        assert result is None  # 16/30... wait, let me recalculate.

        # Let me rebuild: 30 events total needed.
        # We want > 50% of window to be one error type.
        # 16/30 = 53.3% > 50% → should trigger.
        # So: 14 successes + 16 timeouts = 30 events.
        # But above we did 14 + 16 = 30. The 30th was a timeout.
        # At event 30: window has 14 successes + 16 timeouts.
        # 16/30 = 0.533 > 0.5 → trigger.
        # Actually above we have 14 + 15 + 1 = 30. Let me redo cleanly.
```

Actually, let me write a cleaner test:

```python
class TestErrorRateWindow:
    """Error rate sliding window detection."""

    def test_rate_triggers_when_threshold_exceeded(self):
        """16 timeouts out of 30 completions = 53% > 50% threshold → fatal."""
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
```

- [x] **2.2: Run test to verify it fails**

Run: `pytest tests/test_failure_detector.py::TestErrorRateWindow::test_rate_triggers_when_threshold_exceeded -v`
Expected: FAIL — the window mechanism is not implemented yet.

- [x] **2.3: Add sliding window state and logic to FailureDetector**

Update `custom_analyser/failure_detector.py`:

Add imports at top:

```python
from collections import Counter, deque
```

Add to `__init__`:

```python
        # Sliding window state
        self._window: deque[str] = deque(maxlen=error_rate_window)
        self._window_counts: Counter[str] = Counter()
```

Update `record()` to add window tracking after the consecutive check, but before the final return. The method should return at the first fatal condition found (either mechanism):

```python
    def record(
        self, status: str, error_type: str | None = None
    ) -> FatalCondition | None:
        """Record a completion event. Returns FatalCondition if threshold breached."""
        # --- Consecutive streak check ---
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

        # --- Error rate sliding window ---
        event = error_type if status == "error" else "success"
        if len(self._window) == self._window.maxlen:
            evicted = self._window[0]
            self._window_counts[evicted] -= 1
        self._window.append(event)
        self._window_counts[event] += 1

        if len(self._window) == self._window.maxlen:
            for err_type, count in self._window_counts.items():
                if err_type != "success" and count / len(self._window) > self._rate_threshold:
                    return FatalCondition(
                        reason=(
                            f"'{err_type}' error rate {count}/{len(self._window)} "
                            f"({count / len(self._window):.0%}) exceeds "
                            f"{self._rate_threshold:.0%} threshold"
                        ),
                        error_type=err_type,
                    )

        return None
```

- [x] **2.4: Run test to verify it passes**

Run: `pytest tests/test_failure_detector.py::TestErrorRateWindow::test_rate_triggers_when_threshold_exceeded -v`
Expected: PASS

- [x] **2.5: Write test — window not full, no evaluation**

```python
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
```

- [x] **2.6: Run test to verify it passes**

Run: `pytest tests/test_failure_detector.py::TestErrorRateWindow::test_no_evaluation_before_window_full -v`
Expected: PASS

- [x] **2.7: Write test — at-threshold does not trigger (strict greater-than)**

```python
    def test_at_threshold_does_not_trigger(self):
        """15/30 = 50% = threshold exactly → no trigger (must exceed, not equal)."""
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
```

- [x] **2.8: Run test to verify it passes**

Run: `pytest tests/test_failure_detector.py::TestErrorRateWindow::test_at_threshold_does_not_trigger -v`
Expected: PASS

- [x] **2.9: Write test — sliding eviction keeps window accurate**

```python
    def test_sliding_window_evicts_old_events(self):
        """Old events falling off the window can bring the rate below threshold."""
        detector = FailureDetector(
            consecutive_failure_limit=100,
            error_rate_window=10,
            error_rate_threshold=0.5,
        )
        # Fill window with 10 timeouts → 10/10 = 100%
        for _ in range(10):
            detector.record("error", "timeout")

        # Now add 6 successes — these evict 6 old timeouts.
        # Window becomes: 4 timeouts + 6 successes → 4/10 = 40% < 50%.
        for _ in range(6):
            result = detector.record("success")
        assert result is None
```

- [x] **2.10: Run test to verify it passes**

Run: `pytest tests/test_failure_detector.py::TestErrorRateWindow::test_sliding_window_evicts_old_events -v`
Expected: PASS

- [x] **2.11: Write test — per-type counting (mixed error types)**

```python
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
```

- [x] **2.12: Run test to verify it passes**

Run: `pytest tests/test_failure_detector.py::TestErrorRateWindow::test_per_type_counting -v`
Expected: PASS

- [x] **2.13: Run all FailureDetector tests**

Run: `pytest tests/test_failure_detector.py -v`
Expected: All pass

- [x] **2.14: Commit**
  ✓ Done as specified

```bash
git add custom_analyser/failure_detector.py tests/test_failure_detector.py
git commit -m "feat(failure_detector): error rate sliding window detection"
```

---

### Task 3: ResultWriter — Directory Setup and Config Snapshot

**Files:**
- Create: `custom_analyser/result_writer.py`
- Create: `tests/test_result_writer.py`

ResultWriter handles all disk output. Constructor: `ResultWriter(analysis_key: str, run_number: int, base_dir: Path = Path.cwd())`. Stores the run path internally: `base_dir / "output" / analysis_key / f"run_{run_number}"`.

This task covers `setup_run_directory()`.

- [x] **3.1: Write test — setup creates directory tree and config snapshot**

```python
# tests/test_result_writer.py
"""Tests for the ResultWriter component."""

from pathlib import Path

from custom_analyser.result_writer import ResultWriter


class TestSetupRunDirectory:
    """Directory creation and config snapshot."""

    def test_creates_directory_tree_and_config(self, tmp_path):
        writer = ResultWriter("classification_v1", run_number=1, base_dir=tmp_path)
        config_yaml = "analysis_key: classification_v1\nprompt: Classify this.\n"

        run_dir = writer.setup_run_directory(config_yaml)

        expected = tmp_path / "output" / "classification_v1" / "run_1"
        assert run_dir == expected
        assert (expected / "results").is_dir()
        config_path = expected / "config.yaml"
        assert config_path.read_text() == config_yaml
```

- [x] **3.2: Run test to verify it fails**

Run: `pytest tests/test_result_writer.py::TestSetupRunDirectory::test_creates_directory_tree_and_config -v`
Expected: FAIL — `ModuleNotFoundError: No module named 'custom_analyser.result_writer'`

- [x] **3.3: Create result_writer module with setup_run_directory**

```python
# custom_analyser/result_writer.py
"""Disk output — atomic per-document writes, config snapshots, aggregation."""

from pathlib import Path


class ResultWriter:
    """Handles all disk output for a run.

    Constructor computes the run path: base_dir/output/{key}/run_{N}.
    Uses atomic writes (tmp + fsync + rename) for per-document results.
    See architecture.md Section 6 (Key Constraints).
    """

    def __init__(
        self,
        analysis_key: str,
        run_number: int,
        base_dir: Path = Path.cwd(),
    ):
        self._run_dir = base_dir / "output" / analysis_key / f"run_{run_number}"

    def setup_run_directory(self, config_yaml: str) -> Path:
        """Create the run directory tree and write the frozen config snapshot.

        Creates: output/{key}/run_{N}/results/
        Writes: output/{key}/run_{N}/config.yaml (verbatim copy of raw YAML)

        Returns the run directory path (orchestrator uses this for log handler setup).
        """
        results_dir = self._run_dir / "results"
        results_dir.mkdir(parents=True, exist_ok=True)
        config_path = self._run_dir / "config.yaml"
        config_path.write_text(config_yaml)
        return self._run_dir
```

- [x] **3.4: Run test to verify it passes**

Run: `pytest tests/test_result_writer.py::TestSetupRunDirectory::test_creates_directory_tree_and_config -v`
Expected: PASS

- [x] **3.5: Write test — returns correct path for various inputs**

```python
    def test_run_directory_path_format(self, tmp_path):
        writer = ResultWriter("cross_refs", run_number=3, base_dir=tmp_path)
        run_dir = writer.setup_run_directory("key: cross_refs\n")
        assert run_dir == tmp_path / "output" / "cross_refs" / "run_3"
        assert run_dir.is_dir()
```

- [x] **3.6: Run test to verify it passes**

Run: `pytest tests/test_result_writer.py::TestSetupRunDirectory::test_run_directory_path_format -v`
Expected: PASS

- [x] **3.7: Commit**
  ✓ Done as specified

```bash
git add custom_analyser/result_writer.py tests/test_result_writer.py
git commit -m "feat(result_writer): directory setup and config snapshot"
```

---

### Task 4: ResultWriter — Atomic Per-Document Writes

**Files:**
- Modify: `custom_analyser/result_writer.py`
- Modify: `tests/test_result_writer.py`

`write_result(doc_id: str, result: dict) -> None` — Atomic write: serialize to JSON → write to `results/{doc_id}.json.tmp` → fsync → `os.rename()` to `results/{doc_id}.json`. The result dict contains whatever the caller passes (see data.md Section 3.1).

- [x] **4.1: Write test — write_result creates correct JSON file**

Add a new test class:

```python
import json


class TestWriteResult:
    """Atomic per-document result writes."""

    def test_writes_result_as_json(self, tmp_path):
        writer = ResultWriter("test_key", run_number=1, base_dir=tmp_path)
        writer.setup_run_directory("config: test\n")

        result = {
            "doc_id": "507f1f77bcf86cd799439011",
            "status": "success",
            "result": {"doc_type": "regulation"},
            "error": None,
            "processed_at": "2026-02-24T14:32:01Z",
            "config_hash": "abc123",
            "model": "test-model",
            "tokens": {"input": 100, "output": 50},
            "duration_ms": 500,
            "retries": 0,
            "source_fields": {"title": "Test Doc"},
            "full_prompt": "Classify this document.",
        }
        writer.write_result("507f1f77bcf86cd799439011", result)

        result_path = tmp_path / "output" / "test_key" / "run_1" / "results" / "507f1f77bcf86cd799439011.json"
        assert result_path.exists()
        loaded = json.loads(result_path.read_text())
        assert loaded == result
```

- [x] **4.2: Run test to verify it fails**

Run: `pytest tests/test_result_writer.py::TestWriteResult::test_writes_result_as_json -v`
Expected: FAIL — `AttributeError: 'ResultWriter' object has no attribute 'write_result'`

- [x] **4.3: Implement write_result with atomic writes**

Add to `result_writer.py`:

Import at top:

```python
import json
import os
```

Add method to `ResultWriter`:

```python
    def write_result(self, doc_id: str, result: dict) -> None:
        """Atomically write a per-document result to disk.

        Write to .tmp → fsync → os.rename(). Ensures no partial files on crash.
        See architecture.md Section 6 (Atomic disk writes).
        """
        final_path = self._run_dir / "results" / f"{doc_id}.json"
        tmp_path = final_path.with_suffix(".json.tmp")
        data = json.dumps(result, indent=2)
        fd = os.open(str(tmp_path), os.O_WRONLY | os.O_CREAT | os.O_TRUNC)
        try:
            os.write(fd, data.encode())
            os.fsync(fd)
        finally:
            os.close(fd)
        os.rename(str(tmp_path), str(final_path))
```

- [x] **4.4: Run test to verify it passes**

Run: `pytest tests/test_result_writer.py::TestWriteResult::test_writes_result_as_json -v`
Expected: PASS

- [x] **4.5: Write test — no .tmp file left behind after write**

```python
    def test_no_tmp_file_remains(self, tmp_path):
        writer = ResultWriter("test_key", run_number=1, base_dir=tmp_path)
        writer.setup_run_directory("config: test\n")

        writer.write_result("abc123", {"status": "success"})

        results_dir = tmp_path / "output" / "test_key" / "run_1" / "results"
        tmp_files = list(results_dir.glob("*.tmp"))
        assert tmp_files == []
```

- [x] **4.6: Run test to verify it passes**

Run: `pytest tests/test_result_writer.py::TestWriteResult::test_no_tmp_file_remains -v`
Expected: PASS

- [x] **4.7: Write test — writes error result too (not just success)**

```python
    def test_writes_error_result(self, tmp_path):
        writer = ResultWriter("test_key", run_number=1, base_dir=tmp_path)
        writer.setup_run_directory("config: test\n")

        result = {
            "doc_id": "err_doc_001",
            "status": "error",
            "result": None,
            "error": {"type": "timeout", "message": "Request timed out", "retriable": True, "attempts": 4},
        }
        writer.write_result("err_doc_001", result)

        result_path = tmp_path / "output" / "test_key" / "run_1" / "results" / "err_doc_001.json"
        loaded = json.loads(result_path.read_text())
        assert loaded["status"] == "error"
        assert loaded["error"]["type"] == "timeout"
```

- [x] **4.8: Run test to verify it passes**

Run: `pytest tests/test_result_writer.py::TestWriteResult::test_writes_error_result -v`
Expected: PASS

- [x] **4.9: Commit**
  ✓ Done as specified

```bash
git add custom_analyser/result_writer.py tests/test_result_writer.py
git commit -m "feat(result_writer): atomic per-document writes"
```

---

### Task 5: ResultWriter — Aggregation Output

**Files:**
- Modify: `custom_analyser/result_writer.py`
- Modify: `tests/test_result_writer.py`

`write_aggregation(aggregation: dict) -> None` — Writes `aggregation.json` to the run directory. Plain write (not atomic — one-shot post-processing, not crash-recovery critical).

- [x] **5.1: Write test — write_aggregation creates correct file**

```python
class TestWriteAggregation:
    """Post-processing aggregation output."""

    def test_writes_aggregation_json(self, tmp_path):
        writer = ResultWriter("test_key", run_number=1, base_dir=tmp_path)
        writer.setup_run_directory("config: test\n")

        aggregation = {
            "run_number": 1,
            "document_count": 90,
            "success_count": 89,
            "error_count": 1,
            "field_discovery": {"doc_type": {"count": 89, "percentage": 100.0}},
            "value_counts": {"doc_type": {"regulation": 45, "statute": 25}},
            "numeric_stats": {"confidence": {"min": 0.65, "max": 0.98, "mean": 0.87}},
            "custom": None,
        }
        writer.write_aggregation(aggregation)

        agg_path = tmp_path / "output" / "test_key" / "run_1" / "aggregation.json"
        assert agg_path.exists()
        loaded = json.loads(agg_path.read_text())
        assert loaded == aggregation
```

- [x] **5.2: Run test to verify it fails**

Run: `pytest tests/test_result_writer.py::TestWriteAggregation::test_writes_aggregation_json -v`
Expected: FAIL — `AttributeError: 'ResultWriter' object has no attribute 'write_aggregation'`

- [x] **5.3: Implement write_aggregation**

Add to `ResultWriter`:

```python
    def write_aggregation(self, aggregation: dict) -> None:
        """Write the aggregation summary to disk.

        Plain write (not atomic) — this is a one-shot post-processing step,
        not crash-recovery critical.
        """
        agg_path = self._run_dir / "aggregation.json"
        agg_path.write_text(json.dumps(aggregation, indent=2))
```

- [x] **5.4: Run test to verify it passes**

Run: `pytest tests/test_result_writer.py::TestWriteAggregation::test_writes_aggregation_json -v`
Expected: PASS

- [x] **5.5: Run all ResultWriter tests**

Run: `pytest tests/test_result_writer.py -v`
Expected: All pass

- [x] **5.6: Commit**
  ✓ Done as specified

```bash
git add custom_analyser/result_writer.py tests/test_result_writer.py
git commit -m "feat(result_writer): aggregation output"
```

---

### Task 6: ResultAggregator — Auto-Aggregation (Field Discovery, Value Counts, Numeric Stats)

**Files:**
- Create: `custom_analyser/result_aggregator.py`
- Create: `tests/test_result_aggregator.py`

`aggregate(results, run_number, total_count, error_count, custom_aggregations=None) -> dict`

This is a stateless function. `results` is the list of successful result dicts (the `result` field from each successful document). Returns the `AggregationSummary` shape per data.md Section 4.8.

Auto-aggregation (single pass over results):
- **Field discovery:** Count presence of each field. Report count and percentage (over `success_count = len(results)`).
- **Value counts:** For fields with ≤20 unique values, report `{value: count}`. Fields above threshold are in field_discovery only.
- **Numeric stats:** For numeric fields, compute min/max/mean.

- [x] **6.1: Write test — empty results**

```python
# tests/test_result_aggregator.py
"""Tests for the ResultAggregator component."""

from custom_analyser.result_aggregator import aggregate


class TestAutoAggregation:
    """Field discovery, value counts, and numeric stats."""

    def test_empty_results(self):
        result = aggregate(
            results=[],
            run_number=1,
            total_count=0,
            error_count=0,
        )
        assert result == {
            "run_number": 1,
            "document_count": 0,
            "success_count": 0,
            "error_count": 0,
            "field_discovery": {},
            "value_counts": {},
            "numeric_stats": {},
            "custom": None,
        }
```

- [x] **6.2: Run test to verify it fails**

Run: `pytest tests/test_result_aggregator.py::TestAutoAggregation::test_empty_results -v`
Expected: FAIL — `ModuleNotFoundError`

- [x] **6.3: Create result_aggregator module with aggregate function skeleton**

```python
# custom_analyser/result_aggregator.py
"""Post-processing aggregation — field discovery, value counts, numeric stats."""

from typing import Any


def aggregate(
    results: list[dict],
    run_number: int,
    total_count: int,
    error_count: int,
    custom_aggregations: list[dict] | None = None,
) -> dict:
    """Aggregate successful result dicts into an AggregationSummary.

    Args:
        results: List of result dicts (the 'result' field from each successful document).
        run_number: Which run produced these results.
        total_count: Total documents in this run (success + error).
        error_count: Number of errored documents.
        custom_aggregations: User-defined aggregation configs. None if not configured.

    Returns:
        AggregationSummary dict per data.md Section 4.8.
    """
    success_count = len(results)

    field_discovery: dict[str, dict[str, Any]] = {}
    value_counts: dict[str, dict[str, int]] = {}
    numeric_stats: dict[str, dict[str, float]] = {}

    if results:
        # Single pass: collect per-field data
        field_values: dict[str, list] = {}
        for result in results:
            for key, value in result.items():
                field_values.setdefault(key, []).append(value)

        for field, values in field_values.items():
            count = len(values)
            percentage = round(count / success_count * 100.0, 1) if success_count > 0 else 0.0
            field_discovery[field] = {"count": count, "percentage": percentage}

            # Numeric stats
            numeric_values = [v for v in values if isinstance(v, (int, float)) and not isinstance(v, bool)]
            if numeric_values and len(numeric_values) == count:
                numeric_stats[field] = {
                    "min": min(numeric_values),
                    "max": max(numeric_values),
                    "mean": round(sum(numeric_values) / len(numeric_values), 2),
                }

            # Value counts (≤20 unique values)
            unique = set()
            counts: dict[str, int] = {}
            skip = False
            for v in values:
                str_v = str(v) if not isinstance(v, str) else v
                unique.add(str_v)
                if len(unique) > 20:
                    skip = True
                    break
                counts[str_v] = counts.get(str_v, 0) + 1
            if not skip:
                value_counts[field] = counts

    custom = None

    return {
        "run_number": run_number,
        "document_count": total_count,
        "success_count": success_count,
        "error_count": error_count,
        "field_discovery": field_discovery,
        "value_counts": value_counts,
        "numeric_stats": numeric_stats,
        "custom": custom,
    }
```

- [x] **6.4: Run test to verify it passes**

Run: `pytest tests/test_result_aggregator.py::TestAutoAggregation::test_empty_results -v`
Expected: PASS

- [x] **6.5: Write test — field discovery counts and percentages**

```python
    def test_field_discovery(self):
        results = [
            {"doc_type": "regulation", "confidence": 0.9},
            {"doc_type": "statute", "confidence": 0.8},
            {"doc_type": "guidance"},  # no confidence
        ]
        result = aggregate(results=results, run_number=1, total_count=4, error_count=1)

        assert result["field_discovery"]["doc_type"] == {"count": 3, "percentage": 100.0}
        assert result["field_discovery"]["confidence"] == {"count": 2, "percentage": 66.7}
        assert result["success_count"] == 3
        assert result["document_count"] == 4
        assert result["error_count"] == 1
```

- [x] **6.6: Run test to verify it passes**

Run: `pytest tests/test_result_aggregator.py::TestAutoAggregation::test_field_discovery -v`
Expected: PASS

- [x] **6.7: Write test — value counts for low cardinality**

```python
    def test_value_counts_low_cardinality(self):
        results = [
            {"doc_type": "regulation"},
            {"doc_type": "regulation"},
            {"doc_type": "statute"},
            {"doc_type": "guidance"},
        ]
        result = aggregate(results=results, run_number=1, total_count=4, error_count=0)

        assert result["value_counts"]["doc_type"] == {
            "regulation": 2,
            "statute": 1,
            "guidance": 1,
        }
```

- [x] **6.8: Run test to verify it passes**

Run: `pytest tests/test_result_aggregator.py::TestAutoAggregation::test_value_counts_low_cardinality -v`
Expected: PASS

- [x] **6.9: Write test — value counts excluded for high cardinality (>20 unique)**

```python
    def test_value_counts_excluded_for_high_cardinality(self):
        results = [{"reasoning": f"unique_value_{i}"} for i in range(21)]
        result = aggregate(results=results, run_number=1, total_count=21, error_count=0)

        assert "reasoning" in result["field_discovery"]
        assert "reasoning" not in result["value_counts"]
```

- [x] **6.10: Run test to verify it passes**

Run: `pytest tests/test_result_aggregator.py::TestAutoAggregation::test_value_counts_excluded_for_high_cardinality -v`
Expected: PASS

- [x] **6.11: Write test — numeric stats**

```python
    def test_numeric_stats(self):
        results = [
            {"confidence": 0.65},
            {"confidence": 0.87},
            {"confidence": 0.98},
        ]
        result = aggregate(results=results, run_number=1, total_count=3, error_count=0)

        stats = result["numeric_stats"]["confidence"]
        assert stats["min"] == 0.65
        assert stats["max"] == 0.98
        assert stats["mean"] == 0.83  # (0.65 + 0.87 + 0.98) / 3 = 0.8333...
```

- [x] **6.12: Run test to verify it passes**

Run: `pytest tests/test_result_aggregator.py::TestAutoAggregation::test_numeric_stats -v`
Expected: PASS — if mean rounding doesn't match, adjust. `round((0.65 + 0.87 + 0.98) / 3, 2)` = `round(0.8333..., 2)` = `0.83`.

- [x] **6.13: Write test — numeric stats only for fully-numeric fields**

```python
    def test_numeric_stats_only_for_fully_numeric_fields(self):
        """Fields with mixed types (some numeric, some not) should not get numeric stats."""
        results = [
            {"score": 0.9},
            {"score": "high"},  # non-numeric value
        ]
        result = aggregate(results=results, run_number=1, total_count=2, error_count=0)

        assert "score" not in result["numeric_stats"]
```

- [x] **6.14: Run test to verify it passes**

Run: `pytest tests/test_result_aggregator.py::TestAutoAggregation::test_numeric_stats_only_for_fully_numeric_fields -v`
Expected: PASS

- [x] **6.15: Write test — booleans are not treated as numeric**

```python
    def test_booleans_not_numeric(self):
        """bool is a subclass of int in Python but should not be treated as numeric."""
        results = [
            {"is_valid": True},
            {"is_valid": False},
            {"is_valid": True},
        ]
        result = aggregate(results=results, run_number=1, total_count=3, error_count=0)

        assert "is_valid" not in result["numeric_stats"]
```

- [x] **6.16: Run test to verify it passes**

Run: `pytest tests/test_result_aggregator.py::TestAutoAggregation::test_booleans_not_numeric -v`
Expected: PASS

- [x] **6.17: Commit**
  ✓ Done as specified

```bash
git add custom_analyser/result_aggregator.py tests/test_result_aggregator.py
git commit -m "feat(result_aggregator): auto-aggregation — field discovery, value counts, numeric stats"
```

---

### Task 7: ResultAggregator — Custom Aggregations

**Files:**
- Modify: `custom_analyser/result_aggregator.py`
- Modify: `tests/test_result_aggregator.py`

Three custom aggregation types, each a private function:
- `_cross_tab(results, row_field, column_field) -> dict` — Cross-tabulate two fields.
- `_flatten_count(results, field) -> dict` — Flatten arrays and count values.
- `_group_stats(results, group_by, stat_field) -> dict` — Min/max/mean grouped by categorical.

Custom aggregation configs come from `data.md` Section 2.12. Each entry has `name`, `type`, and type-specific fields.

- [x] **7.1: Write test — cross_tab**

Add a new test class:

```python
class TestCustomAggregations:
    """User-defined custom aggregation types."""

    def test_cross_tab(self):
        results = [
            {"doc_type": "regulation", "jurisdiction": "UK"},
            {"doc_type": "regulation", "jurisdiction": "US"},
            {"doc_type": "regulation", "jurisdiction": "UK"},
            {"doc_type": "statute", "jurisdiction": "UK"},
        ]
        aggregations = [
            {"name": "type_by_jurisdiction", "type": "cross_tab", "row_field": "doc_type", "column_field": "jurisdiction"},
        ]
        result = aggregate(
            results=results, run_number=1, total_count=4, error_count=0,
            custom_aggregations=aggregations,
        )

        custom = result["custom"]
        assert custom is not None
        cross = custom["type_by_jurisdiction"]
        assert cross == {
            "regulation": {"UK": 2, "US": 1},
            "statute": {"UK": 1},
        }
```

- [x] **7.2: Run test to verify it fails**

Run: `pytest tests/test_result_aggregator.py::TestCustomAggregations::test_cross_tab -v`
Expected: FAIL — `custom` is `None` because custom aggregation dispatch isn't implemented yet.

- [x] **7.3: Implement _cross_tab and custom aggregation dispatch**

Add private helper functions above `aggregate()` in `result_aggregator.py`:

```python
def _cross_tab(results: list[dict], row_field: str, column_field: str) -> dict:
    """Cross-tabulate two fields into a matrix of counts."""
    matrix: dict[str, dict[str, int]] = {}
    for result in results:
        row = result.get(row_field)
        col = result.get(column_field)
        if row is None or col is None:
            continue
        row_key = str(row)
        col_key = str(col)
        matrix.setdefault(row_key, {})
        matrix[row_key][col_key] = matrix[row_key].get(col_key, 0) + 1
    return matrix
```

Add dispatch logic in `aggregate()`, replacing `custom = None`:

```python
    custom = None
    if custom_aggregations:
        custom = {}
        for agg in custom_aggregations:
            agg_type = agg["type"]
            name = agg["name"]
            if agg_type == "cross_tab":
                custom[name] = _cross_tab(results, agg["row_field"], agg["column_field"])
            elif agg_type == "flatten_count":
                custom[name] = _flatten_count(results, agg["field"])
            elif agg_type == "group_stats":
                custom[name] = _group_stats(results, agg["group_by"], agg["stat_field"])
```

Also add stubs for the other two helpers (just so the dispatch doesn't crash):

```python
def _flatten_count(results: list[dict], field: str) -> dict:
    """Flatten array values across all results and count occurrences."""
    raise NotImplementedError


def _group_stats(results: list[dict], group_by: str, stat_field: str) -> dict:
    """Min/max/mean of a numeric field grouped by a categorical field."""
    raise NotImplementedError
```

- [x] **7.4: Run test to verify it passes**

Run: `pytest tests/test_result_aggregator.py::TestCustomAggregations::test_cross_tab -v`
Expected: PASS

- [x] **7.5: Write test — flatten_count**

```python
    def test_flatten_count(self):
        results = [
            {"cross_references": ["Act A", "Act B"]},
            {"cross_references": ["Act B", "Act C"]},
            {"cross_references": ["Act A"]},
        ]
        aggregations = [
            {"name": "all_cross_refs", "type": "flatten_count", "field": "cross_references"},
        ]
        result = aggregate(
            results=results, run_number=1, total_count=3, error_count=0,
            custom_aggregations=aggregations,
        )

        custom = result["custom"]
        assert custom["all_cross_refs"] == {"Act A": 2, "Act B": 2, "Act C": 1}
```

- [x] **7.6: Run test to verify it fails**

Run: `pytest tests/test_result_aggregator.py::TestCustomAggregations::test_flatten_count -v`
Expected: FAIL — `NotImplementedError`

- [x] **7.7: Implement _flatten_count**

Replace the stub:

```python
def _flatten_count(results: list[dict], field: str) -> dict:
    """Flatten array values across all results and count occurrences."""
    counts: dict[str, int] = {}
    for result in results:
        values = result.get(field)
        if not isinstance(values, list):
            continue
        for v in values:
            key = str(v)
            counts[key] = counts.get(key, 0) + 1
    return counts
```

- [x] **7.8: Run test to verify it passes**

Run: `pytest tests/test_result_aggregator.py::TestCustomAggregations::test_flatten_count -v`
Expected: PASS

- [x] **7.9: Write test — group_stats**

```python
    def test_group_stats(self):
        results = [
            {"doc_type": "regulation", "confidence": 0.9},
            {"doc_type": "regulation", "confidence": 0.8},
            {"doc_type": "statute", "confidence": 0.7},
            {"doc_type": "statute", "confidence": 0.6},
            {"doc_type": "statute", "confidence": 0.5},
        ]
        aggregations = [
            {"name": "conf_by_type", "type": "group_stats", "group_by": "doc_type", "stat_field": "confidence"},
        ]
        result = aggregate(
            results=results, run_number=1, total_count=5, error_count=0,
            custom_aggregations=aggregations,
        )

        stats = result["custom"]["conf_by_type"]
        assert stats["regulation"] == {"min": 0.8, "max": 0.9, "mean": 0.85}
        assert stats["statute"] == {"min": 0.5, "max": 0.7, "mean": 0.6}
```

- [x] **7.10: Run test to verify it fails**

Run: `pytest tests/test_result_aggregator.py::TestCustomAggregations::test_group_stats -v`
Expected: FAIL — `NotImplementedError`

- [x] **7.11: Implement _group_stats**

Replace the stub:

```python
def _group_stats(results: list[dict], group_by: str, stat_field: str) -> dict:
    """Min/max/mean of a numeric field grouped by a categorical field."""
    groups: dict[str, list[float]] = {}
    for result in results:
        group = result.get(group_by)
        value = result.get(stat_field)
        if group is None or not isinstance(value, (int, float)) or isinstance(value, bool):
            continue
        key = str(group)
        groups.setdefault(key, []).append(value)

    stats: dict[str, dict[str, float]] = {}
    for key, values in groups.items():
        stats[key] = {
            "min": min(values),
            "max": max(values),
            "mean": round(sum(values) / len(values), 2),
        }
    return stats
```

- [x] **7.12: Run test to verify it passes**

Run: `pytest tests/test_result_aggregator.py::TestCustomAggregations::test_group_stats -v`
Expected: PASS

- [x] **7.13: Write test — custom aggregation with missing fields gracefully skipped**

```python
    def test_cross_tab_skips_docs_with_missing_fields(self):
        results = [
            {"doc_type": "regulation", "jurisdiction": "UK"},
            {"doc_type": "statute"},  # no jurisdiction
            {"jurisdiction": "US"},   # no doc_type
        ]
        aggregations = [
            {"name": "crosstab", "type": "cross_tab", "row_field": "doc_type", "column_field": "jurisdiction"},
        ]
        result = aggregate(
            results=results, run_number=1, total_count=3, error_count=0,
            custom_aggregations=aggregations,
        )

        # Only the first doc has both fields
        assert result["custom"]["crosstab"] == {"regulation": {"UK": 1}}
```

- [x] **7.14: Run test to verify it passes**

Run: `pytest tests/test_result_aggregator.py::TestCustomAggregations::test_cross_tab_skips_docs_with_missing_fields -v`
Expected: PASS

- [x] **7.15: Write test — no custom aggregations configured**

```python
    def test_no_custom_aggregations(self):
        result = aggregate(
            results=[{"doc_type": "regulation"}],
            run_number=1,
            total_count=1,
            error_count=0,
            custom_aggregations=None,
        )
        assert result["custom"] is None
```

- [x] **7.16: Run test to verify it passes**

Run: `pytest tests/test_result_aggregator.py::TestCustomAggregations::test_no_custom_aggregations -v`
Expected: PASS

- [x] **7.17: Run all ResultAggregator tests**

Run: `pytest tests/test_result_aggregator.py -v`
Expected: All pass

- [x] **7.18: Commit**
  ✓ Done as specified

```bash
git add custom_analyser/result_aggregator.py tests/test_result_aggregator.py
git commit -m "feat(result_aggregator): custom aggregations — cross_tab, flatten_count, group_stats"
```

---

### Task 8: Full Chunk Verification

**Files:** None (verification only)

- [x] **8.1: Run all chunk 5 tests together**

Run: `pytest tests/test_failure_detector.py tests/test_result_writer.py tests/test_result_aggregator.py -v`
Expected: All pass

- [x] **8.2: Run the full test suite**

Run: `pytest -v`
Expected: All tests pass. No regressions from chunks 1-4.

- [x] **8.3: Verify module structure**
  ✓ Done as specified

Confirm these three files exist and have no import errors:

```bash
python -c "from custom_analyser.failure_detector import FailureDetector, FatalCondition; print('failure_detector OK')"
python -c "from custom_analyser.result_writer import ResultWriter; print('result_writer OK')"
python -c "from custom_analyser.result_aggregator import aggregate; print('result_aggregator OK')"
```

Expected: All three print OK with no errors.
