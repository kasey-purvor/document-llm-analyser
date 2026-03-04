# CLI & Console Interface Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use executing-plans to implement this plan task-by-task.

**Goal:** Build the thin interactive layer that sequences orchestrator phase methods, handles user interaction, and renders all console output via `rich`.

**Architecture:** The CLI is functions-not-a-class (no persistent state — orchestrator holds all state). Exception: `ProgressDisplay` is a class because it manages `rich.Live` context and running counters. The CLI talks only to the orchestrator interface — no direct interaction with leaf components. All expected errors are caught in `main()` and printed as clean single-line messages (no tracebacks).

**Tech Stack:** Python 3.11, argparse, rich (Console, Panel, Progress, Live, Table), pydantic (ValidationError catch), yaml, sys

**Existing code state:** 220 tests passing. `orchestrator.py` has `PreflightResult`, `RunResult`, `ProgressEvent`, `CostEstimate`, `VersionStatus` dataclasses. `__main__.py` is a stub. No `cli.py` or `test_cli.py` yet.

---

## Task 1: Orchestrator Additions (PreflightResult samples, RunResult.status)

Small additions to the existing orchestrator to surface data the CLI needs.

**Files:**
- Modify: `custom_analyser/orchestrator.py`
- Modify: `tests/test_orchestrator.py`

- [x] **1.1: Write failing test — PreflightResult has sample_documents and sample_prompt**

Add a test that calls `preflight()` and asserts the result has `sample_documents` (list of dicts, max 3 items, each with the configured fields extracted) and `sample_prompt` (non-empty string).

This test extends the existing preflight test. The existing test infrastructure in `test_orchestrator.py` already has helpers for creating an orchestrator with a real MongoDB instance. Re-use that infrastructure.

```python
def test_preflight_includes_samples(self, orchestrator, test_db):
    """preflight() populates sample_documents (up to 3) and sample_prompt."""
    preflight = orchestrator.preflight()
    # sample_documents: list of dicts with extracted fields
    assert isinstance(preflight.sample_documents, list)
    assert 1 <= len(preflight.sample_documents) <= 3
    for sample in preflight.sample_documents:
        assert isinstance(sample, dict)
        # Should contain the configured fields
        assert "title" in sample

    # sample_prompt: one fully rendered prompt
    assert isinstance(preflight.sample_prompt, str)
    assert len(preflight.sample_prompt) > 0
```

**Note:** This test will need to integrate with the existing test class/fixture structure in `test_orchestrator.py`. Read that file to understand the fixture pattern before writing. The test data setup (inserting documents into MongoDB) is already handled by existing fixtures — add to the existing preflight test section.

- [x] **1.2: Run test to verify it fails**

Run: `conda run -n document_llm_analyser pytest tests/test_orchestrator.py -k "test_preflight_includes_samples" -v`
Expected: FAIL — `PreflightResult` has no `sample_documents` or `sample_prompt` field yet.

- [x] **1.3: Implement PreflightResult sample fields + populate in preflight()**

In `orchestrator.py`:

1. Add fields to the `PreflightResult` dataclass:
```python
@dataclass
class PreflightResult:
    """All data the CLI needs for the pre-flight display. See data.md 4.5."""
    document_count: int
    field_coverage: dict[str, FieldCoverage]
    cost_estimate: CostEstimate
    version_status: VersionStatus
    sample_documents: list[dict]
    sample_prompt: str
```

2. In `preflight()`, after the token counting loop, populate the new fields. The data is already computed — `samples` are the raw MongoDB documents, and prompts are built in the loop. Collect up to 3 extracted samples and keep the first prompt:

```python
# In preflight(), inside the token counting loop, collect samples
sample_documents = []
sample_prompt = ""
for i, sample in enumerate(samples):
    source_fields = _extract_fields_from_sample(sample, config.fields)
    prompt = build_prompt(
        config.prompt, source_fields, config.field_format, json_schema
    )
    token_counts.append(len(enc.encode(prompt)))
    if i < 3:
        sample_documents.append(source_fields)
    if i == 0:
        sample_prompt = prompt

# ... then in the return:
return PreflightResult(
    document_count=document_count,
    field_coverage=field_coverage,
    cost_estimate=cost_estimate,
    version_status=version_status,
    sample_documents=sample_documents,
    sample_prompt=sample_prompt,
)
```

**Important:** Refactor the token counting loop to collect samples as a side effect, don't add a second loop. The `source_fields` and `prompt` variables are already computed inside the loop — just capture the first few.

- [x] **1.4: Run test to verify it passes**

Run: `conda run -n document_llm_analyser pytest tests/test_orchestrator.py -k "test_preflight_includes_samples" -v`
Expected: PASS

- [x] **1.5: Write failing test — RunResult has status field**

Add a test that runs the orchestrator and asserts `run_result.status` exists and equals `"completed"` for a normal run.

```python
def test_run_result_has_status_completed(self, ...):
    """run() returns RunResult with status='completed' on normal finish."""
    run_result, _ = orchestrator.run(1)
    assert run_result.status == "completed"
```

**Note:** Integrate with the existing run test infrastructure. The existing tests already have fixtures that set up documents and mock the LLM provider. Re-use those. Check what's already tested to avoid duplication — if there's an existing test that calls `run()` and checks the result, extend it rather than creating a separate full setup.

- [x] **1.6: Run test to verify it fails**

Run: `conda run -n document_llm_analyser pytest tests/test_orchestrator.py -k "test_run_result_has_status" -v`
Expected: FAIL — `RunResult` has no `status` field yet.

- [x] **1.7: Implement RunResult.status**

In `orchestrator.py`:

1. Add `status: str` to the `RunResult` dataclass:
```python
@dataclass
class RunResult:
    """Final run summary. See data.md 4.7."""
    run_number: int
    success_count: int
    error_count: int
    skipped_count: int
    total_duration_seconds: float
    total_tokens: dict
    total_cost: float
    status: str
```

2. In the `run()` method's return statement, add `status=run_status`:
```python
return RunResult(
    run_number=run_number,
    success_count=success_count,
    error_count=error_count,
    skipped_count=skipped_count,
    total_duration_seconds=round(duration, 1),
    total_tokens=total_tokens,
    total_cost=total_cost,
    status=run_status,
), aggregation
```

The `run_status` variable already exists and is set to `"completed"` initially, then changed to `"interrupted"` on fatal error or SIGINT.

- [x] **1.8: Run all orchestrator tests to verify nothing broke**

Run: `conda run -n document_llm_analyser pytest tests/test_orchestrator.py -v`
Expected: All tests pass (existing + new). Check that existing tests that construct `RunResult` directly are updated to include the new `status` field if needed — dataclass positional args will break if not.

**Important:** Any existing tests that construct `RunResult(...)` with positional args will need `status` added. Search for `RunResult(` in the test file and update all occurrences.

- [x] **1.9: Commit**

```bash
git add custom_analyser/orchestrator.py tests/test_orchestrator.py
git commit -m "feat(orchestrator): add PreflightResult samples and RunResult.status for CLI"
```
  ✓ Done — also updated existing test_preflight_result and test_run_result dataclass tests to include new fields

---

## Task 2: __main__.py Rewrite

Trivial — replace the stub with a cli.main() import.

**Files:**
- Modify: `custom_analyser/__main__.py`

- [x] **2.1: Rewrite __main__.py**

```python
"""Entry point for python -m custom_analyser."""

from custom_analyser.cli import main

if __name__ == "__main__":
    main()
```

No test for this — it's a two-line entry point. It will be import-tested once cli.py exists. Don't commit yet — this will fail until cli.py is created in the next task.

---

## Task 3: RunMode Dataclass + Argument Parsing

**Files:**
- Create: `custom_analyser/cli.py`
- Create: `tests/test_cli.py`

- [x] **3.1: Write failing tests — _parse_args()**

Create `tests/test_cli.py`. Write tests for argument parsing. These test the function in isolation — no orchestrator, no MongoDB.

```python
"""Tests for CLI argument parsing, run mode resolution, and display rendering."""

import pytest

from custom_analyser.cli import _parse_args


class TestParseArgs:
    """Argument parsing via _parse_args()."""

    def test_default_config_path(self):
        """No --config flag uses default 'analysis_config.yaml'."""
        args = _parse_args([])
        assert args.config == "analysis_config.yaml"

    def test_custom_config_path(self):
        """--config sets the config file path."""
        args = _parse_args(["--config", "my_config.yaml"])
        assert args.config == "my_config.yaml"

    def test_database_override(self):
        """--database overrides config database name."""
        args = _parse_args(["--database", "my_db"])
        assert args.database == "my_db"

    def test_collection_override(self):
        """--collection overrides config collection name."""
        args = _parse_args(["--collection", "my_col"])
        assert args.collection == "my_col"

    def test_dry_run_flag(self):
        """--dry-run sets dry_run to True."""
        args = _parse_args(["--dry-run"])
        assert args.dry_run is True

    def test_dry_run_default_false(self):
        """dry_run defaults to False."""
        args = _parse_args([])
        assert args.dry_run is False

    def test_resume_flag(self):
        """--resume sets resume to True."""
        args = _parse_args(["--resume"])
        assert args.resume is True

    def test_overwrite_flag(self):
        """--overwrite sets overwrite to True."""
        args = _parse_args(["--overwrite"])
        assert args.overwrite is True

    def test_resume_and_overwrite_mutually_exclusive(self):
        """--resume and --overwrite cannot be used together."""
        with pytest.raises(SystemExit):
            _parse_args(["--resume", "--overwrite"])

    def test_run_number(self):
        """--run sets the target run number."""
        args = _parse_args(["--resume", "--run", "3"])
        assert args.run == 3

    def test_run_requires_resume_or_overwrite(self):
        """--run alone is an error (validated post-parse)."""
        # _parse_args doesn't validate this — it's checked in _validate_args
        args = _parse_args(["--run", "5"])
        assert args.run == 5
        # The validation happens in main() or a validation function

    def test_all_flags_combined(self):
        """Multiple flags can be set together (where valid)."""
        args = _parse_args([
            "--config", "custom.yaml",
            "--database", "db",
            "--collection", "col",
            "--dry-run",
            "--resume",
            "--run", "2",
        ])
        assert args.config == "custom.yaml"
        assert args.database == "db"
        assert args.collection == "col"
        assert args.dry_run is True
        assert args.resume is True
        assert args.run == 2

    def test_defaults_for_optional_flags(self):
        """Optional flags default to None/False."""
        args = _parse_args([])
        assert args.database is None
        assert args.collection is None
        assert args.resume is False
        assert args.overwrite is False
        assert args.run is None
```

- [x] **3.2: Run tests to verify they fail**

Run: `conda run -n document_llm_analyser pytest tests/test_cli.py::TestParseArgs -v`
Expected: FAIL — `cli.py` doesn't exist yet.

- [x] **3.3: Create cli.py with RunMode dataclass and _parse_args()**

Create `custom_analyser/cli.py`:

```python
"""CLI interface — argument parsing, user interaction, console output."""

import argparse
import sys
from dataclasses import dataclass, field


@dataclass
class RunMode:
    """Resolved run mode from CLI flags + orchestrator state."""

    run_number: int
    skip_doc_ids: set[str] | None = None
    overwrite: bool = False
    resumed_from_run_number: int | None = None
    cli_flags: dict = field(default_factory=dict)
    dry_run: bool = False
    resume_stats: dict | None = None


def _parse_args(argv: list[str] | None = None) -> argparse.Namespace:
    """Parse CLI arguments.

    Args:
        argv: Argument list. None = sys.argv[1:] (for testing).

    Returns:
        Parsed arguments namespace.
    """
    parser = argparse.ArgumentParser(
        prog="custom_analyser",
        description="Batch document analysis with LLMs",
    )
    parser.add_argument(
        "--config",
        default="analysis_config.yaml",
        help="Path to config file (default: analysis_config.yaml)",
    )
    parser.add_argument(
        "--database",
        default=None,
        help="Override database name from config",
    )
    parser.add_argument(
        "--collection",
        default=None,
        help="Override collection name from config",
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        default=False,
        help="Preview what would be processed — no LLM calls, no writes",
    )

    mode_group = parser.add_mutually_exclusive_group()
    mode_group.add_argument(
        "--resume",
        action="store_true",
        default=False,
        help="Continue an interrupted run",
    )
    mode_group.add_argument(
        "--overwrite",
        action="store_true",
        default=False,
        help="Delete and redo a run",
    )

    parser.add_argument(
        "--run",
        type=int,
        default=None,
        metavar="N",
        help="Target a specific run number (use with --resume or --overwrite)",
    )

    return parser.parse_args(argv)
```

- [x] **3.4: Run parse_args tests to verify they pass**

Run: `conda run -n document_llm_analyser pytest tests/test_cli.py::TestParseArgs -v`
Expected: All PASS

- [x] **3.5: Commit**

```bash
git add custom_analyser/cli.py tests/test_cli.py custom_analyser/__main__.py
git commit -m "feat(cli): add RunMode dataclass, _parse_args, and __main__.py rewrite"
```

---

## Task 4: _confirm() and _display_config_diff()

Small utility functions. Test display output with `rich.Console(file=StringIO())`.

**Files:**
- Modify: `custom_analyser/cli.py`
- Modify: `tests/test_cli.py`

- [x] **4.1: Write failing tests — _confirm()**

```python
from unittest.mock import patch

from custom_analyser.cli import _confirm


class TestConfirm:
    """User confirmation prompt."""

    def test_confirm_yes_lowercase(self):
        """'y' returns True."""
        with patch("builtins.input", return_value="y"):
            assert _confirm("Proceed?") is True

    def test_confirm_yes_uppercase(self):
        """'Y' returns True."""
        with patch("builtins.input", return_value="Y"):
            assert _confirm("Proceed?") is True

    def test_confirm_no(self):
        """'n' returns False."""
        with patch("builtins.input", return_value="n"):
            assert _confirm("Proceed?") is False

    def test_confirm_empty_returns_false(self):
        """Empty input (just Enter) returns False (default is No)."""
        with patch("builtins.input", return_value=""):
            assert _confirm("Proceed?") is False

    def test_confirm_garbage_returns_false(self):
        """Non y/Y input returns False."""
        with patch("builtins.input", return_value="maybe"):
            assert _confirm("Proceed?") is False
```

- [x] **4.2: Run tests to verify they fail**

Run: `conda run -n document_llm_analyser pytest tests/test_cli.py::TestConfirm -v`
Expected: FAIL — `_confirm` not defined yet.

- [x] **4.3: Implement _confirm()**

Add to `cli.py`:

```python
def _confirm(message: str) -> bool:
    """Prompt user for [y/N] confirmation. Returns True only on y/Y."""
    response = input(f" {message} [y/N] ")
    return response.strip().lower() == "y"
```

- [x] **4.4: Run confirm tests to verify they pass**

Run: `conda run -n document_llm_analyser pytest tests/test_cli.py::TestConfirm -v`
Expected: All PASS

- [x] **4.5: Write failing tests — _display_config_diff()**

This function compares two config dicts (filtered to analysis-affecting fields) and displays changed keys. Uses `rich.Console(file=StringIO())` to capture output.

```python
from io import StringIO
from rich.console import Console

from custom_analyser.cli import _display_config_diff


class TestDisplayConfigDiff:
    """Config diff display for resume/version mismatch."""

    def test_shows_changed_field(self):
        """Changed fields show before/after values."""
        old = {"prompt": "old prompt", "fields": ["title"]}
        new = {"prompt": "new prompt", "fields": ["title"]}
        buf = StringIO()
        console = Console(file=buf, force_terminal=True, width=80)
        _display_config_diff(old, new, console=console)
        output = buf.getvalue()
        assert "prompt" in output
        assert "old prompt" in output
        assert "new prompt" in output

    def test_hides_unchanged_fields(self):
        """Unchanged fields are not displayed."""
        old = {"prompt": "same", "fields": ["title"]}
        new = {"prompt": "same", "fields": ["title"]}
        buf = StringIO()
        console = Console(file=buf, force_terminal=True, width=80)
        _display_config_diff(old, new, console=console)
        output = buf.getvalue()
        # No diff output when nothing changed
        assert "prompt" not in output

    def test_shows_added_field(self):
        """Fields in new but not old are shown."""
        old = {"prompt": "test"}
        new = {"prompt": "test", "output_schema": {"type": "string"}}
        buf = StringIO()
        console = Console(file=buf, force_terminal=True, width=80)
        _display_config_diff(old, new, console=console)
        output = buf.getvalue()
        assert "output_schema" in output

    def test_shows_removed_field(self):
        """Fields in old but not new are shown."""
        old = {"prompt": "test", "output_schema": {"type": "string"}}
        new = {"prompt": "test"}
        buf = StringIO()
        console = Console(file=buf, force_terminal=True, width=80)
        _display_config_diff(old, new, console=console)
        output = buf.getvalue()
        assert "output_schema" in output

    def test_nested_field_change(self):
        """Nested dict changes are shown (e.g., llm.model_id)."""
        old = {"llm": {"model_id": "gpt-4", "temperature": 0.0}}
        new = {"llm": {"model_id": "gpt-5", "temperature": 0.0}}
        buf = StringIO()
        console = Console(file=buf, force_terminal=True, width=80)
        _display_config_diff(old, new, console=console)
        output = buf.getvalue()
        assert "llm" in output
```

- [x] **4.6: Run tests to verify they fail**

Run: `conda run -n document_llm_analyser pytest tests/test_cli.py::TestDisplayConfigDiff -v`
Expected: FAIL — `_display_config_diff` not defined yet.

- [x] **4.7: Implement _display_config_diff()**

Add to `cli.py`:

```python
from rich.console import Console
from rich.text import Text


def _display_config_diff(
    old_snapshot: dict, current_config: dict, *, console: Console | None = None,
) -> None:
    """Display changed analysis-affecting config fields as before/after pairs.

    Compares two config dicts (already filtered to analysis-affecting fields
    by the caller — the audit client stores config_snapshot as model_dump()).
    Walks top-level keys. For nested dicts, compares the whole subtree.

    Args:
        old_snapshot: Previous run's config snapshot (from audit).
        current_config: Current config (model_dump filtered to hashed fields).
        console: Rich console for output (injectable for testing).
    """
    console = console or Console()

    # Collect all keys from both
    all_keys = sorted(set(list(old_snapshot.keys()) + list(current_config.keys())))

    changes = []
    for key in all_keys:
        old_val = old_snapshot.get(key)
        new_val = current_config.get(key)
        if old_val != new_val:
            changes.append((key, old_val, new_val))

    if not changes:
        return

    console.print("\n [bold]Config changes:[/bold]")
    for key, old_val, new_val in changes:
        if old_val is None:
            console.print(f"   [green]+ {key}:[/green] {new_val}")
        elif new_val is None:
            console.print(f"   [red]- {key}:[/red] {old_val}")
        else:
            console.print(f"   [yellow]{key}:[/yellow]")
            console.print(f"     before: {old_val}")
            console.print(f"     after:  {new_val}")
    console.print()
```

**Design note:** The diff compares top-level keys. For nested dicts (like `llm`), it compares the whole subtree — if any nested key changed, the whole subtree is shown as before/after. This is simple and correct — the user sees what changed. A recursive key-by-key diff is over-engineering for this use case (the number of hashed fields is small).

- [x] **4.8: Run tests to verify they pass**

Run: `conda run -n document_llm_analyser pytest tests/test_cli.py::TestDisplayConfigDiff -v`
Expected: All PASS

- [x] **4.9: Commit**

```bash
git add custom_analyser/cli.py tests/test_cli.py
git commit -m "feat(cli): add _confirm and _display_config_diff"
```

  ✓ Done as specified

---

## Task 5: _resolve_run_mode()

The most complex function in the CLI — implements the full behaviour matrix from `design.md` Section 7. Each branch is a separate test.

**Files:**
- Modify: `custom_analyser/cli.py`
- Modify: `tests/test_cli.py`

**Test approach:** Mock the orchestrator methods (`get_resume_statuses`, `get_config_snapshot`, `get_run_metadata`) and `input()` for confirmations. Build `VersionStatus` and `argparse.Namespace` fixtures to drive each matrix path.

- [x] **5.1: Write failing tests — _resolve_run_mode()**

```python
from unittest.mock import MagicMock, patch
from argparse import Namespace

from custom_analyser.cli import _resolve_run_mode, RunMode
from custom_analyser.orchestrator import VersionStatus


def _make_args(**overrides) -> Namespace:
    """Build an argparse.Namespace with defaults."""
    defaults = {
        "config": "analysis_config.yaml",
        "database": None,
        "collection": None,
        "dry_run": False,
        "resume": False,
        "overwrite": False,
        "run": None,
    }
    defaults.update(overrides)
    return Namespace(**defaults)


def _make_version_status(
    has_existing=False, latest_run=None, config_changed=False, next_run=1,
) -> VersionStatus:
    return VersionStatus(
        has_existing_results=has_existing,
        latest_run_number=latest_run,
        config_changed=config_changed,
        next_run_number=next_run,
    )


class TestResolveRunMode:
    """Run mode resolution — behaviour matrix from design.md Section 7."""

    def test_first_run_no_existing_results(self):
        """No existing results → run 1, no flags needed."""
        vs = _make_version_status(has_existing=False, next_run=1)
        args = _make_args()
        orchestrator = MagicMock()
        config = MagicMock()

        mode = _resolve_run_mode(vs, args, orchestrator, config)

        assert mode.run_number == 1
        assert mode.overwrite is False
        assert mode.skip_doc_ids is None

    def test_config_changed_no_flag_user_confirms(self):
        """Config changed, no flag → prompt, user confirms → new version."""
        vs = _make_version_status(
            has_existing=True, latest_run=2, config_changed=True, next_run=3,
        )
        args = _make_args()
        orchestrator = MagicMock()
        orchestrator.get_config_snapshot.return_value = {"prompt": "old"}
        config = MagicMock()
        config.model_dump.return_value = {"prompt": "new"}

        with patch("custom_analyser.cli._confirm", return_value=True):
            with patch("custom_analyser.cli._display_config_diff"):
                mode = _resolve_run_mode(vs, args, orchestrator, config)

        assert mode.run_number == 3

    def test_config_changed_no_flag_user_declines(self):
        """Config changed, no flag → prompt, user declines → sys.exit."""
        vs = _make_version_status(
            has_existing=True, latest_run=2, config_changed=True, next_run=3,
        )
        args = _make_args()
        orchestrator = MagicMock()
        orchestrator.get_config_snapshot.return_value = {"prompt": "old"}
        config = MagicMock()
        config.model_dump.return_value = {"prompt": "new"}

        with patch("custom_analyser.cli._confirm", return_value=False):
            with patch("custom_analyser.cli._display_config_diff"):
                with pytest.raises(SystemExit):
                    _resolve_run_mode(vs, args, orchestrator, config)

    def test_config_unchanged_no_flag_errors(self):
        """Existing results, config unchanged, no flag → error message + exit."""
        vs = _make_version_status(
            has_existing=True, latest_run=1, config_changed=False, next_run=2,
        )
        args = _make_args()
        orchestrator = MagicMock()
        config = MagicMock()

        with pytest.raises(SystemExit):
            _resolve_run_mode(vs, args, orchestrator, config)

    def test_resume_config_match(self):
        """--resume with config match → skip successful, retry errors."""
        vs = _make_version_status(
            has_existing=True, latest_run=2, config_changed=False, next_run=3,
        )
        args = _make_args(resume=True)
        orchestrator = MagicMock()
        orchestrator.get_resume_statuses.return_value = {
            "doc_a": "success",
            "doc_b": "error",
            "doc_c": None,
        }
        config = MagicMock()

        mode = _resolve_run_mode(vs, args, orchestrator, config)

        assert mode.run_number == 2
        assert mode.skip_doc_ids == {"doc_a"}
        assert mode.resumed_from_run_number == 2
        assert mode.resume_stats == {"skip": 1, "retry": 1, "new": 1}

    def test_resume_config_mismatch_user_confirms(self):
        """--resume with config mismatch → warn, user confirms → proceed."""
        vs = _make_version_status(
            has_existing=True, latest_run=1, config_changed=True, next_run=2,
        )
        args = _make_args(resume=True)
        orchestrator = MagicMock()
        orchestrator.get_config_snapshot.return_value = {"prompt": "old"}
        orchestrator.get_resume_statuses.return_value = {"doc_a": "success"}
        config = MagicMock()
        config.model_dump.return_value = {"prompt": "new"}

        with patch("custom_analyser.cli._confirm", return_value=True):
            with patch("custom_analyser.cli._display_config_diff"):
                mode = _resolve_run_mode(vs, args, orchestrator, config)

        assert mode.run_number == 1
        assert mode.resumed_from_run_number == 1

    def test_resume_config_mismatch_user_declines(self):
        """--resume with config mismatch → warn, user declines → exit."""
        vs = _make_version_status(
            has_existing=True, latest_run=1, config_changed=True, next_run=2,
        )
        args = _make_args(resume=True)
        orchestrator = MagicMock()
        orchestrator.get_config_snapshot.return_value = {"prompt": "old"}
        config = MagicMock()
        config.model_dump.return_value = {"prompt": "new"}

        with patch("custom_analyser.cli._confirm", return_value=False):
            with patch("custom_analyser.cli._display_config_diff"):
                with pytest.raises(SystemExit):
                    _resolve_run_mode(vs, args, orchestrator, config)

    def test_overwrite_user_confirms(self):
        """--overwrite → show details, user confirms → overwrite mode."""
        vs = _make_version_status(
            has_existing=True, latest_run=2, config_changed=False, next_run=3,
        )
        args = _make_args(overwrite=True)
        orchestrator = MagicMock()
        orchestrator.get_run_metadata.return_value = {
            "run_number": 2,
            "counts": {"total": 50},
            "started_at": "2026-03-01T10:00:00Z",
        }
        config = MagicMock()

        with patch("custom_analyser.cli._confirm", return_value=True):
            mode = _resolve_run_mode(vs, args, orchestrator, config)

        assert mode.run_number == 2
        assert mode.overwrite is True

    def test_overwrite_user_declines(self):
        """--overwrite → show details, user declines → exit."""
        vs = _make_version_status(
            has_existing=True, latest_run=2, config_changed=False, next_run=3,
        )
        args = _make_args(overwrite=True)
        orchestrator = MagicMock()
        orchestrator.get_run_metadata.return_value = {
            "run_number": 2,
            "counts": {"total": 50},
            "started_at": "2026-03-01T10:00:00Z",
        }
        config = MagicMock()

        with patch("custom_analyser.cli._confirm", return_value=False):
            with pytest.raises(SystemExit):
                _resolve_run_mode(vs, args, orchestrator, config)

    def test_run_flag_with_resume(self):
        """--resume --run 1 targets specific run."""
        vs = _make_version_status(
            has_existing=True, latest_run=3, config_changed=False, next_run=4,
        )
        args = _make_args(resume=True, run=1)
        orchestrator = MagicMock()
        orchestrator.get_run_metadata.return_value = {"run_number": 1}
        orchestrator.get_resume_statuses.return_value = {"doc_a": "error"}
        config = MagicMock()

        mode = _resolve_run_mode(vs, args, orchestrator, config)

        assert mode.run_number == 1
        assert mode.resumed_from_run_number == 1

    def test_run_flag_with_overwrite(self):
        """--overwrite --run 1 targets specific run."""
        vs = _make_version_status(
            has_existing=True, latest_run=3, config_changed=False, next_run=4,
        )
        args = _make_args(overwrite=True, run=1)
        orchestrator = MagicMock()
        orchestrator.get_run_metadata.return_value = {
            "run_number": 1,
            "counts": {"total": 10},
            "started_at": "2026-03-01T10:00:00Z",
        }
        config = MagicMock()

        with patch("custom_analyser.cli._confirm", return_value=True):
            mode = _resolve_run_mode(vs, args, orchestrator, config)

        assert mode.run_number == 1
        assert mode.overwrite is True

    def test_run_flag_target_not_found_errors(self):
        """--run N where run N doesn't exist → error + exit."""
        vs = _make_version_status(
            has_existing=True, latest_run=3, config_changed=False, next_run=4,
        )
        args = _make_args(resume=True, run=99)
        orchestrator = MagicMock()
        orchestrator.get_run_metadata.return_value = None
        config = MagicMock()

        with pytest.raises(SystemExit):
            _resolve_run_mode(vs, args, orchestrator, config)

    def test_run_flag_without_resume_or_overwrite_errors(self):
        """--run N alone → error + exit."""
        vs = _make_version_status(has_existing=True, latest_run=1)
        args = _make_args(run=5)
        orchestrator = MagicMock()
        config = MagicMock()

        with pytest.raises(SystemExit):
            _resolve_run_mode(vs, args, orchestrator, config)

    def test_resume_no_existing_results_errors(self):
        """--resume with no existing results → error + exit."""
        vs = _make_version_status(has_existing=False)
        args = _make_args(resume=True)
        orchestrator = MagicMock()
        config = MagicMock()

        with pytest.raises(SystemExit):
            _resolve_run_mode(vs, args, orchestrator, config)

    def test_overwrite_no_existing_results_errors(self):
        """--overwrite with no existing results → error + exit."""
        vs = _make_version_status(has_existing=False)
        args = _make_args(overwrite=True)
        orchestrator = MagicMock()
        config = MagicMock()

        with pytest.raises(SystemExit):
            _resolve_run_mode(vs, args, orchestrator, config)

    def test_cli_flags_captured_in_run_mode(self):
        """RunMode.cli_flags snapshot includes all relevant flags."""
        vs = _make_version_status(has_existing=False, next_run=1)
        args = _make_args(dry_run=True)
        orchestrator = MagicMock()
        config = MagicMock()

        mode = _resolve_run_mode(vs, args, orchestrator, config)

        assert "resume" in mode.cli_flags
        assert "overwrite" in mode.cli_flags
        assert "dry_run" in mode.cli_flags
        assert "run" in mode.cli_flags
```

- [x] **5.2: Run tests to verify they fail**

Run: `conda run -n document_llm_analyser pytest tests/test_cli.py::TestResolveRunMode -v`
Expected: FAIL — `_resolve_run_mode` not defined yet.

- [x] **5.3: Implement _resolve_run_mode()**

Add to `cli.py`. This is the most complex function — implements the full behaviour matrix. Comments map each branch to the design doc.

```python
def _resolve_run_mode(
    version_status: "VersionStatus",
    args: argparse.Namespace,
    orchestrator,
    config: "Config",
    *,
    console: Console | None = None,
) -> RunMode:
    """Apply the repeat-run behaviour matrix (design.md Section 7).

    Returns a RunMode describing what to do, or calls sys.exit(1) on
    decline/error.

    Args:
        version_status: From orchestrator.preflight().
        args: Parsed CLI arguments.
        orchestrator: Orchestrator instance (for resume/overwrite queries).
        config: Validated Config object.
        console: Rich console for output (injectable for testing).
    """
    console = console or Console()
    vs = version_status

    cli_flags = {
        "resume": args.resume,
        "overwrite": args.overwrite,
        "dry_run": args.dry_run,
        "run": args.run,
    }

    # Validate --run requires --resume or --overwrite
    if args.run is not None and not args.resume and not args.overwrite:
        console.print("[red]Error:[/red] --run requires --resume or --overwrite")
        sys.exit(1)

    # Validate --resume/--overwrite require existing results
    if (args.resume or args.overwrite) and not vs.has_existing_results:
        flag = "--resume" if args.resume else "--overwrite"
        console.print(
            f"[red]Error:[/red] {flag} specified but no existing results "
            f"found for this analysis key"
        )
        sys.exit(1)

    # Validate --run N target exists
    if args.run is not None:
        run_meta = orchestrator.get_run_metadata(args.run)
        if run_meta is None:
            console.print(
                f"[red]Error:[/red] Run {args.run} not found for this analysis key"
            )
            sys.exit(1)

    # --- First run (no existing results) ---
    if not vs.has_existing_results:
        return RunMode(
            run_number=1,
            cli_flags=cli_flags,
            dry_run=args.dry_run,
        )

    # --- Resume ---
    if args.resume:
        target_run = args.run if args.run is not None else vs.latest_run_number

        # Config mismatch warning
        if vs.config_changed:
            old_snapshot = orchestrator.get_config_snapshot(target_run)
            if old_snapshot is not None:
                _display_config_diff(old_snapshot, config.model_dump(), console=console)
            console.print(
                " [yellow]Warning:[/yellow] Config has changed since this run. "
                "Resumed documents will use the current config."
            )
            if not _confirm("Continue with resume?"):
                sys.exit(1)

        # Get resume statuses
        run_key = f"run_{target_run}"
        statuses = orchestrator.get_resume_statuses(run_key)
        skip_ids = {
            doc_id for doc_id, status in statuses.items() if status == "success"
        }
        retry_count = sum(
            1 for status in statuses.values() if status == "error"
        )
        new_count = sum(1 for status in statuses.values() if status is None)

        return RunMode(
            run_number=target_run,
            skip_doc_ids=skip_ids if skip_ids else None,
            resumed_from_run_number=target_run,
            cli_flags=cli_flags,
            dry_run=args.dry_run,
            resume_stats={
                "skip": len(skip_ids),
                "retry": retry_count,
                "new": new_count,
            },
        )

    # --- Overwrite ---
    if args.overwrite:
        target_run = args.run if args.run is not None else vs.latest_run_number
        run_meta = orchestrator.get_run_metadata(target_run)

        if run_meta is not None:
            console.print(f"\n Run {run_meta['run_number']}:")
            console.print(f"   Documents: {run_meta['counts']['total']}")
            console.print(f"   Started:   {run_meta['started_at']}")

        if not _confirm(f"Archive and replace run {target_run}?"):
            sys.exit(1)

        return RunMode(
            run_number=target_run,
            overwrite=True,
            cli_flags=cli_flags,
            dry_run=args.dry_run,
        )

    # --- Existing results, no flag ---
    if vs.config_changed:
        # Config changed → offer new version
        old_snapshot = orchestrator.get_config_snapshot(vs.latest_run_number)
        if old_snapshot is not None:
            _display_config_diff(old_snapshot, config.model_dump(), console=console)

        if not _confirm(f"Create run {vs.next_run_number} with new config?"):
            sys.exit(1)

        return RunMode(
            run_number=vs.next_run_number,
            cli_flags=cli_flags,
            dry_run=args.dry_run,
        )

    # Config unchanged, no flag → error
    console.print(
        "[red]Error:[/red] Results already exist for this analysis key "
        "with the same config. Use --resume to continue or change your "
        "config to create a new version."
    )
    sys.exit(1)
```

- [x] **5.4: Run tests to verify they pass**

Run: `conda run -n document_llm_analyser pytest tests/test_cli.py::TestResolveRunMode -v`
Expected: All PASS

- [x] **5.5: Commit**

```bash
git add custom_analyser/cli.py tests/test_cli.py
git commit -m "feat(cli): add _resolve_run_mode with full behaviour matrix"
```

  ✓ Done as specified

---

## Task 6: Display Functions (_display_preflight, _display_final_summary)

Render the pre-flight and final summary panels using `rich`. Test with captured console output.

**Files:**
- Modify: `custom_analyser/cli.py`
- Modify: `tests/test_cli.py`

- [x] **6.1: Write failing tests — _display_preflight()**

```python
from custom_analyser.cli import _display_preflight, RunMode
from custom_analyser.orchestrator import (
    CostEstimate,
    PreflightResult,
    VersionStatus,
)
from custom_analyser.document_client import FieldCoverage


def _make_preflight(**overrides) -> PreflightResult:
    """Build a PreflightResult with sensible defaults."""
    defaults = dict(
        document_count=100,
        field_coverage={
            "title": FieldCoverage(
                field="title", total_docs=100, docs_with_field=100, percentage=100.0,
            ),
        },
        cost_estimate=CostEstimate(
            sample_size=50,
            avg_input_tokens=500,
            estimated_output_tokens=200,
            total_estimated_tokens=70000,
            estimated_cost=0.45,
        ),
        version_status=VersionStatus(
            has_existing_results=False,
            latest_run_number=None,
            config_changed=False,
            next_run_number=1,
        ),
        sample_documents=[{"title": "Test Doc"}],
        sample_prompt="Analyse this: Test Doc",
    )
    defaults.update(overrides)
    return PreflightResult(**defaults)


def _make_config_mock(
    analysis_key="classification_v1",
    db_name="my_db",
    collection="my_col",
    model_id="anthropic/claude-sonnet-4",
    limit=100,
):
    """Build a mock config for display functions."""
    config = MagicMock()
    config.analysis_key = analysis_key
    config.database.name = db_name
    config.database.collection = collection
    config.llm.model_id = model_id
    config.selection.limit = limit
    config.pricing.input_per_million = 3.0
    config.pricing.output_per_million = 15.0
    return config


class TestDisplayPreflight:
    """Pre-flight summary display."""

    def test_shows_analysis_header(self):
        """Displays ANALYSIS: {key} (run N) header."""
        buf = StringIO()
        console = Console(file=buf, force_terminal=True, width=80)
        preflight = _make_preflight()
        config = _make_config_mock()
        mode = RunMode(run_number=1, cli_flags={}, dry_run=False)

        _display_preflight(config, preflight, mode, console=console)
        output = buf.getvalue()

        assert "ANALYSIS" in output
        assert "classification_v1" in output
        assert "run 1" in output

    def test_shows_source_and_document_count(self):
        """Displays source database.collection and document count."""
        buf = StringIO()
        console = Console(file=buf, force_terminal=True, width=80)
        preflight = _make_preflight()
        config = _make_config_mock()
        mode = RunMode(run_number=1, cli_flags={}, dry_run=False)

        _display_preflight(config, preflight, mode, console=console)
        output = buf.getvalue()

        assert "my_db.my_col" in output
        assert "100" in output

    def test_shows_model_and_cost(self):
        """Displays model and cost estimate."""
        buf = StringIO()
        console = Console(file=buf, force_terminal=True, width=80)
        preflight = _make_preflight()
        config = _make_config_mock()
        mode = RunMode(run_number=1, cli_flags={}, dry_run=False)

        _display_preflight(config, preflight, mode, console=console)
        output = buf.getvalue()

        assert "claude-sonnet-4" in output
        assert "$0.45" in output

    def test_omits_cost_when_zero(self):
        """Cost line omitted when pricing rates are zero."""
        buf = StringIO()
        console = Console(file=buf, force_terminal=True, width=80)
        preflight = _make_preflight(
            cost_estimate=CostEstimate(
                sample_size=50, avg_input_tokens=500,
                estimated_output_tokens=200, total_estimated_tokens=70000,
                estimated_cost=0.0,
            ),
        )
        config = _make_config_mock()
        config.pricing.input_per_million = 0.0
        config.pricing.output_per_million = 0.0
        mode = RunMode(run_number=1, cli_flags={}, dry_run=False)

        _display_preflight(config, preflight, mode, console=console)
        output = buf.getvalue()

        assert "cost" not in output.lower() or "$0.00" not in output

    def test_shows_field_coverage_below_100(self):
        """Field coverage table shown when any field is below 100%."""
        buf = StringIO()
        console = Console(file=buf, force_terminal=True, width=80)
        preflight = _make_preflight(
            field_coverage={
                "title": FieldCoverage(
                    field="title", total_docs=100, docs_with_field=100,
                    percentage=100.0,
                ),
                "jurisdiction": FieldCoverage(
                    field="jurisdiction", total_docs=100, docs_with_field=95,
                    percentage=95.0,
                ),
            },
        )
        config = _make_config_mock()
        mode = RunMode(run_number=1, cli_flags={}, dry_run=False)

        _display_preflight(config, preflight, mode, console=console)
        output = buf.getvalue()

        assert "jurisdiction" in output
        assert "95" in output

    def test_shows_resume_stats(self):
        """Resume stats shown when resume_stats is present."""
        buf = StringIO()
        console = Console(file=buf, force_terminal=True, width=80)
        preflight = _make_preflight()
        config = _make_config_mock()
        mode = RunMode(
            run_number=1, cli_flags={}, dry_run=False,
            resume_stats={"skip": 45, "retry": 3, "new": 2},
            resumed_from_run_number=1,
        )

        _display_preflight(config, preflight, mode, console=console)
        output = buf.getvalue()

        assert "45" in output
        assert "resume" in output.lower() or "complete" in output.lower()

    def test_dry_run_shows_sample_documents(self):
        """Dry-run mode shows sample documents and rendered prompt."""
        buf = StringIO()
        console = Console(file=buf, force_terminal=True, width=80)
        preflight = _make_preflight(
            sample_documents=[
                {"title": "Doc A", "jurisdiction": "UK"},
                {"title": "Doc B", "jurisdiction": "US"},
            ],
            sample_prompt="Classify this document:\ntitle: Doc A\njurisdiction: UK",
        )
        config = _make_config_mock()
        mode = RunMode(run_number=1, cli_flags={}, dry_run=True)

        _display_preflight(config, preflight, mode, console=console)
        output = buf.getvalue()

        assert "Doc A" in output
        assert "Classify this document" in output
```

- [x] **6.2: Run tests to verify they fail**

Run: `conda run -n document_llm_analyser pytest tests/test_cli.py::TestDisplayPreflight -v`
Expected: FAIL — `_display_preflight` not defined yet.

- [x] **6.3: Implement _display_preflight()**

Add to `cli.py`:

```python
from rich.panel import Panel
from rich.table import Table


def _display_preflight(
    config, preflight: "PreflightResult", run_mode: RunMode,
    *, console: Console | None = None,
) -> None:
    """Render the pre-flight summary panel (design.md Section 11).

    Args:
        config: Validated Config object.
        preflight: PreflightResult from orchestrator.preflight().
        run_mode: Resolved RunMode.
        console: Rich console for output (injectable for testing).
    """
    console = console or Console()
    ce = preflight.cost_estimate

    # Header
    console.print()
    console.rule(
        f"[bold] ANALYSIS: {config.analysis_key} (run {run_mode.run_number}) [/bold]",
        style="bold",
    )
    console.print()

    # Source
    source = f"{config.database.name}.{config.database.collection}"
    console.print(f" Source:     {source}")

    # Documents
    doc_str = f"{preflight.document_count} matched"
    if config.selection.limit:
        doc_str += f" (limit: {config.selection.limit})"
    console.print(f" Documents:  {doc_str}")

    # Model
    console.print(f" Model:      {config.llm.model_id}")

    # Cost estimate (omit if zero pricing)
    if ce.estimated_cost > 0:
        console.print(
            f" Est. cost:  ~${ce.estimated_cost:.2f} "
            f"({ce.total_estimated_tokens:,} tokens)"
        )

    # Field coverage (only if any below 100%)
    incomplete = {
        name: fc for name, fc in preflight.field_coverage.items()
        if fc.percentage < 100.0
    }
    if incomplete:
        console.print()
        table = Table(show_header=True, show_edge=False, pad_edge=False)
        table.add_column("Field")
        table.add_column("Coverage", justify="right")
        table.add_column("Count", justify="right")
        for name, fc in incomplete.items():
            table.add_row(
                name,
                f"{fc.percentage:.1f}%",
                f"{fc.docs_with_field}/{fc.total_docs}",
            )
        console.print(table)

    # Resume stats
    if run_mode.resume_stats:
        rs = run_mode.resume_stats
        console.print(
            f"\n Resumed — {rs['skip']} already complete, "
            f"{rs['retry']} to retry, {rs['new']} new"
        )

    # Dry-run extras: sample documents and rendered prompt
    if run_mode.dry_run and preflight.sample_documents:
        console.print("\n [bold]Sample documents:[/bold]")
        for i, sample in enumerate(preflight.sample_documents):
            console.print(f"\n   Document {i + 1}:")
            for field_name, value in sample.items():
                display_val = str(value)
                if len(display_val) > 200:
                    display_val = display_val[:200] + "..."
                console.print(f"     {field_name}: {display_val}")

        console.print("\n [bold]Rendered prompt (document 1):[/bold]")
        console.print(Panel(preflight.sample_prompt, expand=False))

    console.print()
```

- [x] **6.4: Run display_preflight tests to verify they pass**

Run: `conda run -n document_llm_analyser pytest tests/test_cli.py::TestDisplayPreflight -v`
Expected: All PASS

- [x] **6.5: Write failing tests — _display_final_summary()**

```python
from custom_analyser.cli import _display_final_summary
from custom_analyser.orchestrator import RunResult


def _make_run_result(**overrides) -> RunResult:
    """Build a RunResult with sensible defaults."""
    defaults = dict(
        run_number=1,
        success_count=89,
        error_count=1,
        skipped_count=10,
        total_duration_seconds=165.0,
        total_tokens={"input": 120000, "output": 23500},
        total_cost=0.45,
        status="completed",
    )
    defaults.update(overrides)
    return RunResult(**defaults)


def _make_aggregation(**overrides) -> dict:
    """Build an AggregationSummary dict with sensible defaults."""
    defaults = {
        "run_number": 1,
        "document_count": 100,
        "success_count": 89,
        "error_count": 1,
        "field_discovery": {
            "doc_type": {"count": 89, "percentage": 100.0},
            "confidence": {"count": 89, "percentage": 100.0},
        },
        "value_counts": {
            "doc_type": {
                "regulation": 45,
                "statute": 25,
                "guidance": 14,
                "other": 5,
            },
        },
        "numeric_stats": {
            "confidence": {"min": 0.65, "max": 0.98, "mean": 0.87},
        },
        "custom": None,
    }
    defaults.update(overrides)
    return defaults


class TestDisplayFinalSummary:
    """Final summary display after run completion."""

    def test_shows_complete_header(self):
        """Completed run shows COMPLETE header."""
        buf = StringIO()
        console = Console(file=buf, force_terminal=True, width=80)
        config = _make_config_mock()
        result = _make_run_result(status="completed")

        _display_final_summary(config, result, None, console=console)
        output = buf.getvalue()

        assert "COMPLETE" in output
        assert "classification_v1" in output

    def test_shows_interrupted_header(self):
        """Interrupted run shows INTERRUPTED header + resume hint."""
        buf = StringIO()
        console = Console(file=buf, force_terminal=True, width=80)
        config = _make_config_mock()
        result = _make_run_result(status="interrupted")

        _display_final_summary(config, result, None, console=console)
        output = buf.getvalue()

        assert "INTERRUPTED" in output
        assert "--resume" in output

    def test_shows_result_counts(self):
        """Displays success, error, and skipped counts."""
        buf = StringIO()
        console = Console(file=buf, force_terminal=True, width=80)
        config = _make_config_mock()
        result = _make_run_result()

        _display_final_summary(config, result, None, console=console)
        output = buf.getvalue()

        assert "89" in output
        assert "1" in output  # error

    def test_shows_duration_and_rate(self):
        """Displays duration and docs/min rate."""
        buf = StringIO()
        console = Console(file=buf, force_terminal=True, width=80)
        config = _make_config_mock()
        result = _make_run_result(
            total_duration_seconds=165.0,
            success_count=89,
            error_count=1,
            skipped_count=10,
        )

        _display_final_summary(config, result, None, console=console)
        output = buf.getvalue()

        assert "2m" in output or "165" in output

    def test_shows_aggregation_value_counts(self):
        """Aggregation section shows value distribution."""
        buf = StringIO()
        console = Console(file=buf, force_terminal=True, width=80)
        config = _make_config_mock()
        result = _make_run_result()
        aggregation = _make_aggregation()

        _display_final_summary(config, result, aggregation, console=console)
        output = buf.getvalue()

        assert "doc_type" in output
        assert "regulation" in output
        assert "45" in output

    def test_shows_aggregation_numeric_stats(self):
        """Aggregation section shows numeric min/avg/max."""
        buf = StringIO()
        console = Console(file=buf, force_terminal=True, width=80)
        config = _make_config_mock()
        result = _make_run_result()
        aggregation = _make_aggregation()

        _display_final_summary(config, result, aggregation, console=console)
        output = buf.getvalue()

        assert "confidence" in output
        assert "0.65" in output
        assert "0.87" in output
        assert "0.98" in output

    def test_no_aggregation_when_none(self):
        """No aggregation section when aggregation is None."""
        buf = StringIO()
        console = Console(file=buf, force_terminal=True, width=80)
        config = _make_config_mock()
        result = _make_run_result()

        _display_final_summary(config, result, None, console=console)
        output = buf.getvalue()

        assert "AGGREGATION" not in output

    def test_shows_output_path(self):
        """Displays the output directory path."""
        buf = StringIO()
        console = Console(file=buf, force_terminal=True, width=80)
        config = _make_config_mock()
        result = _make_run_result()

        _display_final_summary(config, result, None, console=console)
        output = buf.getvalue()

        assert "output/classification_v1/run_1" in output

    def test_high_cardinality_field(self):
        """Fields with >20 unique values show cardinality note."""
        buf = StringIO()
        console = Console(file=buf, force_terminal=True, width=80)
        config = _make_config_mock()
        result = _make_run_result()
        aggregation = _make_aggregation(
            field_discovery={
                "reasoning": {"count": 89, "percentage": 100.0},
            },
            value_counts={},
            numeric_stats={},
        )

        _display_final_summary(config, result, aggregation, console=console)
        output = buf.getvalue()

        assert "reasoning" in output
        # Should show unique values note or similar
```

- [x] **6.6: Run tests to verify they fail**

Run: `conda run -n document_llm_analyser pytest tests/test_cli.py::TestDisplayFinalSummary -v`
Expected: FAIL — `_display_final_summary` not defined yet.

- [x] **6.7: Implement _display_final_summary()**

Add to `cli.py`:

```python
def _format_duration(seconds: float) -> str:
    """Format seconds as human-readable duration (e.g., '2m 45s')."""
    if seconds < 60:
        return f"{seconds:.1f}s"
    minutes = int(seconds // 60)
    secs = int(seconds % 60)
    return f"{minutes}m {secs:02d}s"


def _display_final_summary(
    config, run_result: "RunResult", aggregation: dict | None,
    *, console: Console | None = None,
) -> None:
    """Render the final summary after run completion (design.md Section 11).

    Args:
        config: Validated Config object.
        run_result: RunResult from orchestrator.run().
        aggregation: AggregationSummary dict or None.
        console: Rich console for output (injectable for testing).
    """
    console = console or Console()

    # Header
    header = "COMPLETE" if run_result.status == "completed" else "INTERRUPTED"
    console.print()
    console.rule(
        f"[bold] {header}: {config.analysis_key} (run {run_result.run_number}) [/bold]",
        style="bold",
    )
    console.print()

    # Result counts
    console.print(
        f" Results:   {run_result.success_count} successful "
        f"| {run_result.error_count} error "
        f"| {run_result.skipped_count} skipped"
    )

    # Duration and rate
    processed = run_result.success_count + run_result.error_count
    duration_str = _format_duration(run_result.total_duration_seconds)
    if run_result.total_duration_seconds > 0 and processed > 0:
        rate = processed / (run_result.total_duration_seconds / 60)
        console.print(f" Duration:  {duration_str} ({rate:.1f} docs/min)")
    else:
        console.print(f" Duration:  {duration_str}")

    # Tokens and cost
    total_tokens = (
        run_result.total_tokens["input"] + run_result.total_tokens["output"]
    )
    if run_result.total_cost > 0:
        console.print(
            f" Tokens:    {total_tokens:,} (~${run_result.total_cost:.2f})"
        )
    else:
        console.print(f" Tokens:    {total_tokens:,}")

    # Aggregation
    if aggregation is not None:
        console.print()
        console.rule(
            f"[bold] AGGREGATION "
            f"({aggregation['success_count']} successful documents, "
            f"{aggregation['error_count']} error) [/bold]",
            style="dim",
        )
        console.print()

        fd = aggregation.get("field_discovery", {})
        vc = aggregation.get("value_counts", {})
        ns = aggregation.get("numeric_stats", {})

        for field_name, info in fd.items():
            count = info["count"]
            pct = info["percentage"]
            success_count = aggregation["success_count"]

            if field_name in vc:
                # Value counts
                values = vc[field_name]
                unique_count = len(values)
                console.print(
                    f" [bold]{field_name}[/bold] "
                    f"({unique_count} unique, {count}/{success_count} — {pct:.0f}%):"
                )
                for val, val_count in sorted(
                    values.items(), key=lambda x: -x[1],
                ):
                    val_pct = (
                        val_count / count * 100 if count > 0 else 0
                    )
                    console.print(
                        f"   {val:<20s} {val_count:>5d} ({val_pct:.0f}%)"
                    )
                console.print()

            elif field_name in ns:
                # Numeric stats
                stats = ns[field_name]
                console.print(
                    f" [bold]{field_name}[/bold] "
                    f"(numeric, {count}/{success_count} — {pct:.0f}%):"
                )
                console.print(
                    f"   min={stats['min']} | avg={stats['mean']} "
                    f"| max={stats['max']}"
                )
                console.print()

            else:
                # High cardinality or no special handling
                console.print(
                    f" [bold]{field_name}[/bold] "
                    f"({count}/{success_count} — {pct:.0f}%): "
                    f"see output file"
                )
                console.print()

        # Custom aggregation
        if aggregation.get("custom"):
            console.print(" [bold]Custom aggregations:[/bold]")
            for key, value in aggregation["custom"].items():
                console.print(f"   {key}: {value}")
            console.print()

    # Output path
    console.print(
        f" Output: output/{config.analysis_key}/run_{run_result.run_number}/"
    )

    # Resume hint for interrupted runs
    if run_result.status == "interrupted":
        console.print(" Use --resume to continue.")

    console.rule(style="bold")
    console.print()
```

- [x] **6.8: Run tests to verify they pass**

Run: `conda run -n document_llm_analyser pytest tests/test_cli.py::TestDisplayFinalSummary -v`
Expected: All PASS

- [x] **6.9: Commit**

```bash
git add custom_analyser/cli.py tests/test_cli.py
git commit -m "feat(cli): add _display_preflight and _display_final_summary"
```

  ⚠️ Deviation — 6.4: Tests used `Console(file=buf, no_color=True, width=80)` instead of `force_terminal=True` as plan specified. Rich's `force_terminal=True` injects ANSI escape codes that split strings (e.g., "run 1" → "run \x1b[1;36m1\x1b[0m"), breaking assertions. `no_color=True` produces clean output suitable for string matching.

---

## Task 7: ProgressDisplay Class

Stateful class managing `rich.Live` context — progress bar, recent events, running stats and cost.

**Files:**
- Modify: `custom_analyser/cli.py`
- Modify: `tests/test_cli.py`

- [x] **7.1: Write failing tests — ProgressDisplay**

```python
from custom_analyser.cli import ProgressDisplay
from custom_analyser.orchestrator import ProgressEvent


def _make_progress_event(
    doc_id="doc_abc123",
    status="success",
    duration_ms=1100,
    error_message=None,
    error_type=None,
    tokens=None,
    sequence_number=1,
) -> ProgressEvent:
    return ProgressEvent(
        doc_id=doc_id,
        status=status,
        duration_ms=duration_ms,
        error_message=error_message,
        error_type=error_type,
        tokens=tokens or {"input": 500, "output": 200},
        sequence_number=sequence_number,
    )


class TestProgressDisplay:
    """ProgressDisplay manages rich.Live context and running stats."""

    def test_update_tracks_success_count(self):
        """update() increments success count on successful events."""
        config = _make_config_mock()
        pd = ProgressDisplay(total=10, skipped=0, config=config)
        pd.update(_make_progress_event(status="success"))
        assert pd._success_count == 1

    def test_update_tracks_error_count(self):
        """update() increments error count on error events."""
        config = _make_config_mock()
        pd = ProgressDisplay(total=10, skipped=0, config=config)
        pd.update(_make_progress_event(status="error", error_type="timeout"))
        assert pd._error_count == 1

    def test_update_accumulates_tokens(self):
        """update() accumulates token counts."""
        config = _make_config_mock()
        pd = ProgressDisplay(total=10, skipped=0, config=config)
        pd.update(_make_progress_event(tokens={"input": 500, "output": 200}))
        pd.update(_make_progress_event(tokens={"input": 300, "output": 100}))
        assert pd._total_tokens["input"] == 800
        assert pd._total_tokens["output"] == 300

    def test_update_tracks_recent_events(self):
        """update() maintains deque of last 5 events."""
        config = _make_config_mock()
        pd = ProgressDisplay(total=10, skipped=0, config=config)
        for i in range(7):
            pd.update(_make_progress_event(
                doc_id=f"doc_{i}", sequence_number=i + 1,
            ))
        assert len(pd._recent_events) == 5
        # Oldest two dropped
        assert pd._recent_events[0].doc_id == "doc_2"

    def test_resume_pre_fills_progress(self):
        """For resume, progress starts pre-filled with skipped count."""
        config = _make_config_mock()
        pd = ProgressDisplay(total=100, skipped=45, config=config)
        # total for bar = skipped + total = 145
        # bar starts at 45/145
        assert pd._skipped == 45

    def test_context_manager(self):
        """ProgressDisplay works as context manager."""
        config = _make_config_mock()
        pd = ProgressDisplay(total=10, skipped=0, config=config)
        # Just verify __enter__ and __exit__ don't crash
        # (rich.Live starts/stops internally)
        pd.__enter__()
        pd.__exit__(None, None, None)
```

- [x] **7.2: Run tests to verify they fail**

Run: `conda run -n document_llm_analyser pytest tests/test_cli.py::TestProgressDisplay -v`
Expected: FAIL — `ProgressDisplay` not defined yet.

- [x] **7.3: Implement ProgressDisplay**

Add to `cli.py`:

```python
from collections import deque
import time

from rich.live import Live
from rich.progress import Progress, BarColumn, TextColumn, TaskID
from rich.layout import Layout


class ProgressDisplay:
    """Live progress display for document processing.

    Manages rich.Live context, progress bar, recent events deque,
    and running cost/token counters.

    Args:
        total: Number of documents to process (not including skipped).
        skipped: Number of already-complete documents (resume mode).
        config: Config object for pricing rates.
    """

    def __init__(self, total: int, skipped: int, config):
        self._total_to_process = total
        self._skipped = skipped
        self._config = config

        # Running counters
        self._success_count = 0
        self._error_count = 0
        self._total_tokens = {"input": 0, "output": 0}
        self._start_time = time.monotonic()
        self._recent_events: deque = deque(maxlen=5)

        # Rich components
        self._progress = Progress(
            TextColumn("[progress.description]{task.description}"),
            BarColumn(),
            TextColumn("{task.completed}/{task.total} ({task.percentage:.0f}%)"),
        )
        bar_total = skipped + total
        self._task_id: TaskID = self._progress.add_task(
            "Progress", total=bar_total, completed=skipped,
        )
        self._live = Live(self._progress, refresh_per_second=4)

    def update(self, event: "ProgressEvent") -> None:
        """Process a ProgressEvent — update counters and display.

        Called as on_progress callback from orchestrator.run().
        """
        if event.status == "success":
            self._success_count += 1
        else:
            self._error_count += 1

        self._total_tokens["input"] += event.tokens["input"]
        self._total_tokens["output"] += event.tokens["output"]
        self._recent_events.append(event)
        self._progress.advance(self._task_id)
        self._update_display()

    def _update_display(self) -> None:
        """Rebuild the live display with current stats."""
        elapsed = time.monotonic() - self._start_time
        processed = self._success_count + self._error_count
        rate = processed / elapsed if elapsed > 0 else 0
        remaining = (
            (self._total_to_process - processed) / rate
            if rate > 0 else 0
        )

        total_tok = self._total_tokens["input"] + self._total_tokens["output"]
        cost = (
            self._total_tokens["input"]
            * self._config.pricing.input_per_million / 1_000_000
            + self._total_tokens["output"]
            * self._config.pricing.output_per_million / 1_000_000
        )

        # Build recent events text
        lines = []
        for ev in self._recent_events:
            short_id = ev.doc_id[:12] + "..." if len(ev.doc_id) > 12 else ev.doc_id
            if ev.status == "success":
                duration_s = ev.duration_ms / 1000
                lines.append(f"  [{ev.sequence_number}] {short_id} ✓ {duration_s:.1f}s")
            else:
                lines.append(
                    f"  [{ev.sequence_number}] {short_id} ✗ {ev.error_type}"
                )

        recent_text = "\n".join(lines) if lines else ""

        stats_line = (
            f" ✓ {self._success_count} ok | "
            f"✗ {self._error_count} err | "
            f"{rate:.1f} docs/s | "
            f"~{remaining:.0f}s left"
        )
        cost_line = f" {total_tok:,} tokens | ~${cost:.2f} so far"

        from rich.text import Text as RichText
        from rich.panel import Panel as RichPanel
        from rich.console import Group

        display = Group(
            self._progress,
            RichPanel(
                RichText(recent_text) if recent_text else RichText(""),
                title="Recent",
                expand=False,
            ),
            RichText(stats_line),
            RichText(cost_line),
        )
        self._live.update(display)

    def __enter__(self):
        self._start_time = time.monotonic()
        self._live.start()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self._live.stop()
        return False
```

- [x] **7.4: Run tests to verify they pass**

Run: `conda run -n document_llm_analyser pytest tests/test_cli.py::TestProgressDisplay -v`
Expected: All PASS

- [x] **7.5: Commit**

```bash
git add custom_analyser/cli.py tests/test_cli.py
git commit -m "feat(cli): add ProgressDisplay class with live stats"
```

  ✓ Done as specified

---

## Task 8: main() Function

The top-level sequence: parse args → load config → apply overrides → construct orchestrator → preflight → resolve mode → display → confirm → run → summary → close.

**Files:**
- Modify: `custom_analyser/cli.py`
- Modify: `tests/test_cli.py`

- [x] **8.1: Write failing tests — main() integration**

These tests mock the orchestrator entirely and test the CLI sequence.

```python
from custom_analyser.cli import main


class TestMain:
    """main() integration — end-to-end with mocked orchestrator."""

    def test_config_file_not_found(self, capsys):
        """Missing config file prints clean error, no traceback."""
        with pytest.raises(SystemExit) as exc_info:
            main(["--config", "nonexistent.yaml"])
        assert exc_info.value.code != 0
        captured = capsys.readouterr()
        assert "not found" in captured.out.lower() or "not found" in captured.err.lower()

    def test_run_flag_without_modifier_errors(self, capsys):
        """--run N without --resume or --overwrite produces error."""
        # This test needs a valid config to get past config loading.
        # We'll mock the config loading.
        with patch("custom_analyser.cli.Path") as mock_path:
            mock_path.return_value.read_text.return_value = "analysis_key: test"
            with patch("custom_analyser.cli.yaml") as mock_yaml:
                mock_yaml.safe_load.return_value = {}
                with patch("custom_analyser.cli.Config") as mock_config_cls:
                    mock_config_cls.model_validate.return_value = MagicMock()
                    with patch("custom_analyser.cli.Orchestrator") as mock_orch_cls:
                        mock_orch = MagicMock()
                        mock_orch_cls.return_value = mock_orch
                        mock_orch.preflight.return_value = _make_preflight(
                            version_status=_make_version_status(
                                has_existing=True, latest_run=1,
                            ),
                        )
                        with pytest.raises(SystemExit):
                            main(["--run", "5"])

    def test_dry_run_exits_after_display(self, tmp_path):
        """--dry-run displays preflight and exits without calling run()."""
        # Create a minimal config file
        config_path = tmp_path / "config.yaml"
        config_path.write_text("analysis_key: test")

        with patch("custom_analyser.cli.yaml") as mock_yaml:
            mock_yaml.safe_load.return_value = {"analysis_key": "test"}
            with patch("custom_analyser.cli.Config") as mock_config_cls:
                config = _make_config_mock()
                mock_config_cls.model_validate.return_value = config
                with patch("custom_analyser.cli.Orchestrator") as mock_orch_cls:
                    mock_orch = MagicMock()
                    mock_orch_cls.return_value = mock_orch
                    mock_orch.preflight.return_value = _make_preflight()
                    with patch("custom_analyser.cli._display_preflight"):
                        main(["--config", str(config_path), "--dry-run"])

                    # run() should NOT have been called
                    mock_orch.run.assert_not_called()
                    # close() should always be called
                    mock_orch.close.assert_called_once()

    def test_pydantic_validation_error_clean_message(self, tmp_path, capsys):
        """Pydantic ValidationError prints clean error, no traceback."""
        config_path = tmp_path / "config.yaml"
        config_path.write_text("bad: config")

        from pydantic import ValidationError

        with patch("custom_analyser.cli.yaml") as mock_yaml:
            mock_yaml.safe_load.return_value = {"bad": "config"}
            with patch("custom_analyser.cli.Config") as mock_config_cls:
                mock_config_cls.model_validate.side_effect = ValidationError.from_exception_data(
                    "Config", []
                )
                with pytest.raises(SystemExit) as exc_info:
                    main(["--config", str(config_path)])
                assert exc_info.value.code != 0

    def test_mongodb_connection_error_clean_message(self, tmp_path, capsys):
        """pymongo.errors.ConnectionFailure prints clean error."""
        config_path = tmp_path / "config.yaml"
        config_path.write_text("test: config")

        import pymongo.errors

        with patch("custom_analyser.cli.yaml") as mock_yaml:
            mock_yaml.safe_load.return_value = {}
            with patch("custom_analyser.cli.Config") as mock_config_cls:
                mock_config_cls.model_validate.return_value = _make_config_mock()
                with patch("custom_analyser.cli.Orchestrator") as mock_orch_cls:
                    mock_orch_cls.side_effect = pymongo.errors.ConnectionFailure(
                        "connection refused"
                    )
                    with pytest.raises(SystemExit) as exc_info:
                        main(["--config", str(config_path)])
                    assert exc_info.value.code != 0

    def test_orchestrator_close_always_called(self, tmp_path):
        """orchestrator.close() is called even when errors occur."""
        config_path = tmp_path / "config.yaml"
        config_path.write_text("test: config")

        with patch("custom_analyser.cli.yaml") as mock_yaml:
            mock_yaml.safe_load.return_value = {}
            with patch("custom_analyser.cli.Config") as mock_config_cls:
                mock_config_cls.model_validate.return_value = _make_config_mock()
                with patch("custom_analyser.cli.Orchestrator") as mock_orch_cls:
                    mock_orch = MagicMock()
                    mock_orch_cls.return_value = mock_orch
                    mock_orch.preflight.side_effect = ValueError("no docs")
                    with pytest.raises(SystemExit):
                        main(["--config", str(config_path)])
                    mock_orch.close.assert_called_once()
```

**Note:** These tests are heavily mocked because `main()` orchestrates the full sequence. The individual components (parsing, display, run mode) are tested in isolation above. The `main()` tests verify the wiring — that errors produce clean messages, dry-run exits early, close() is always called, etc.

The exact mocking strategy may need adjustment based on how `main()` imports and uses `Path`, `yaml`, `Config`, and `Orchestrator`. Read the implementation first, then adjust mock targets to match the actual import paths.

- [x] **8.2: Run tests to verify they fail**

Run: `conda run -n document_llm_analyser pytest tests/test_cli.py::TestMain -v`
Expected: FAIL — `main()` not defined yet (or is just a placeholder).

- [x] **8.3: Implement main()**

Add to `cli.py`:

```python
from pathlib import Path

import yaml
from pydantic import ValidationError
import pymongo.errors

from custom_analyser.config import Config
from custom_analyser.orchestrator import Orchestrator


def main(argv: list[str] | None = None) -> None:
    """Top-level CLI sequence.

    Parse args → load config → apply overrides → construct orchestrator →
    preflight → resolve run mode → display → confirm/dry-run exit → run →
    final summary → close.

    Args:
        argv: Argument list. None = sys.argv[1:] (for testing).
    """
    console = Console()
    args = _parse_args(argv)
    orchestrator = None

    try:
        # Load config
        config_path = Path(args.config)
        raw_yaml = config_path.read_text()
        data = yaml.safe_load(raw_yaml)

        if data is None:
            console.print(f"[red]Error:[/red] Config file is empty: {config_path}")
            sys.exit(1)
        if not isinstance(data, dict):
            console.print(
                f"[red]Error:[/red] Config file must contain a YAML mapping, "
                f"got {type(data).__name__}: {config_path}"
            )
            sys.exit(1)

        # Apply CLI overrides before validation
        if args.database:
            data.setdefault("database", {})["name"] = args.database
        if args.collection:
            data.setdefault("database", {})["collection"] = args.collection

        config = Config.model_validate(data)

        # Construct orchestrator
        orchestrator = Orchestrator(config, raw_yaml)

        # Pre-flight
        preflight = orchestrator.preflight()

        # Resolve run mode
        run_mode = _resolve_run_mode(
            preflight.version_status, args, orchestrator, config,
            console=console,
        )
        run_mode.dry_run = args.dry_run

        # Display pre-flight summary
        _display_preflight(config, preflight, run_mode, console=console)

        # Dry-run exits here
        if run_mode.dry_run:
            return

        # Confirm
        if not _confirm("Proceed?"):
            sys.exit(0)

        # Run with progress display
        progress_display = ProgressDisplay(
            total=preflight.document_count - (
                len(run_mode.skip_doc_ids) if run_mode.skip_doc_ids else 0
            ),
            skipped=len(run_mode.skip_doc_ids) if run_mode.skip_doc_ids else 0,
            config=config,
        )

        with progress_display:
            run_result, aggregation = orchestrator.run(
                run_mode.run_number,
                skip_doc_ids=run_mode.skip_doc_ids,
                overwrite=run_mode.overwrite,
                cli_flags=run_mode.cli_flags,
                resumed_from_run_number=run_mode.resumed_from_run_number,
                on_progress=progress_display.update,
            )

        # Final summary
        _display_final_summary(config, run_result, aggregation, console=console)

    except FileNotFoundError:
        console.print(f"[red]Error:[/red] Config file not found: {args.config}")
        sys.exit(1)

    except ValidationError as e:
        console.print(f"[red]Config error:[/red]\n{e}")
        sys.exit(1)

    except KeyError as e:
        # Missing env var during Orchestrator construction
        console.print(f"[red]Error:[/red] Environment variable {e} not set")
        sys.exit(1)

    except ValueError as e:
        # 0 docs matched, array-in-path, etc.
        console.print(f"[red]Error:[/red] {e}")
        sys.exit(1)

    except pymongo.errors.ConnectionFailure as e:
        console.print(f"[red]Error:[/red] Could not connect to MongoDB: {e}")
        sys.exit(1)

    finally:
        if orchestrator is not None:
            orchestrator.close()
```

**Key design points:**
- `raw_yaml` (unmodified) goes to orchestrator for verbatim disk snapshot
- CLI overrides applied to the dict before Pydantic validation
- `orchestrator.close()` always called via `finally`
- Expected exceptions caught and printed as clean messages
- Unexpected exceptions propagate naturally (those are bugs)

- [x] **8.4: Run tests to verify they pass**

Run: `conda run -n document_llm_analyser pytest tests/test_cli.py::TestMain -v`
Expected: All PASS

- [x] **8.5: Run full test suite**

Run: `conda run -n document_llm_analyser pytest -v`
Expected: All tests pass (220 existing + new CLI tests).

- [x] **8.6: Commit**

```bash
git add custom_analyser/cli.py tests/test_cli.py
git commit -m "feat(cli): add main() with full sequence wiring and error handling"
```

  ✓ Done — 8.3 moved top-level imports (`Path`, `yaml`, `ValidationError`, `pymongo.errors`, `Console`, `Config`, `Orchestrator`) to module level and removed redundant lazy `from rich.console import Console` inside 4 functions.

---

## Task 9: Final Verification

- [x] **9.1: Run full test suite**

Run: `conda run -n document_llm_analyser pytest -v`
Expected: All tests pass.

- [x] **9.2: Verify imports work end-to-end**

Run: `conda run -n document_llm_analyser python -m custom_analyser --help`
Expected: Shows usage/help text from argparse.

- [x] **9.3: Verify clean error on missing config**

Run: `conda run -n document_llm_analyser python -m custom_analyser --config nonexistent.yaml`
Expected: Clean error message "Error: Config file not found: nonexistent.yaml", exit code 1, no traceback.

- [x] **9.4: Commit final state**

Only if there are uncommitted changes from verification fixes:
```bash
git add -A
git commit -m "fix(cli): verification fixes"
```

  ✓ Done — 9.1: 289 tests pass. 9.2: --help shows usage. 9.3: Clean error "Config file not found: nonexistent.yaml", exit 1, no traceback. 9.4: No verification fixes needed.
