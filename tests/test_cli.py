"""Tests for CLI argument parsing, run mode resolution, and display rendering."""

from io import StringIO
from unittest.mock import MagicMock, patch

import pytest
from rich.console import Console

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


class TestConfirm:
    """User confirmation prompt."""

    def test_confirm_yes_lowercase(self):
        """'y' returns True."""
        from custom_analyser.cli import _confirm
        with patch("builtins.input", return_value="y"):
            assert _confirm("Proceed?") is True

    def test_confirm_yes_uppercase(self):
        """'Y' returns True."""
        from custom_analyser.cli import _confirm
        with patch("builtins.input", return_value="Y"):
            assert _confirm("Proceed?") is True

    def test_confirm_no(self):
        """'n' returns False."""
        from custom_analyser.cli import _confirm
        with patch("builtins.input", return_value="n"):
            assert _confirm("Proceed?") is False

    def test_confirm_empty_returns_false(self):
        """Empty input (just Enter) returns False (default is No)."""
        from custom_analyser.cli import _confirm
        with patch("builtins.input", return_value=""):
            assert _confirm("Proceed?") is False

    def test_confirm_garbage_returns_false(self):
        """Non y/Y input returns False."""
        from custom_analyser.cli import _confirm
        with patch("builtins.input", return_value="maybe"):
            assert _confirm("Proceed?") is False


class TestDisplayConfigDiff:
    """Config diff display for resume/version mismatch."""

    def test_shows_changed_field(self):
        """Changed fields show before/after values."""
        from custom_analyser.cli import _display_config_diff
        old = {"prompt": "old prompt", "fields": ["title"]}
        new = {"prompt": "new prompt", "fields": ["title"]}
        buf = StringIO()
        console = Console(file=buf, no_color=True, width=80)
        _display_config_diff(old, new, console=console)
        output = buf.getvalue()
        assert "prompt" in output
        assert "old prompt" in output
        assert "new prompt" in output

    def test_hides_unchanged_fields(self):
        """Unchanged fields are not displayed."""
        from custom_analyser.cli import _display_config_diff
        old = {"prompt": "same", "fields": ["title"]}
        new = {"prompt": "same", "fields": ["title"]}
        buf = StringIO()
        console = Console(file=buf, no_color=True, width=80)
        _display_config_diff(old, new, console=console)
        output = buf.getvalue()
        assert "prompt" not in output

    def test_shows_added_field(self):
        """Fields in new but not old are shown."""
        from custom_analyser.cli import _display_config_diff
        old = {"prompt": "test"}
        new = {"prompt": "test", "output_schema": {"type": "string"}}
        buf = StringIO()
        console = Console(file=buf, no_color=True, width=80)
        _display_config_diff(old, new, console=console)
        output = buf.getvalue()
        assert "output_schema" in output

    def test_shows_removed_field(self):
        """Fields in old but not new are shown."""
        from custom_analyser.cli import _display_config_diff
        old = {"prompt": "test", "output_schema": {"type": "string"}}
        new = {"prompt": "test"}
        buf = StringIO()
        console = Console(file=buf, no_color=True, width=80)
        _display_config_diff(old, new, console=console)
        output = buf.getvalue()
        assert "output_schema" in output

    def test_nested_field_change(self):
        """Nested dict changes are shown (e.g., llm.model_id)."""
        from custom_analyser.cli import _display_config_diff
        old = {"llm": {"model_id": "gpt-4", "temperature": 0.0}}
        new = {"llm": {"model_id": "gpt-5", "temperature": 0.0}}
        buf = StringIO()
        console = Console(file=buf, no_color=True, width=80)
        _display_config_diff(old, new, console=console)
        output = buf.getvalue()
        assert "llm" in output

    def test_excludes_operational_fields(self):
        """Operational fields (processing, logging, pricing) are excluded."""
        from custom_analyser.cli import _display_config_diff
        old = {
            "prompt": "same",
            "processing": {"max_workers": 4},
            "logging": {"level": "INFO"},
            "pricing": {"input_per_million": 3.0},
        }
        new = {
            "prompt": "same",
            "processing": {"max_workers": 8},
            "logging": {"level": "DEBUG"},
            "pricing": {"input_per_million": 5.0},
        }
        buf = StringIO()
        console = Console(file=buf, no_color=True, width=80)
        _display_config_diff(old, new, console=console)
        output = buf.getvalue()
        # Operational fields should NOT appear in diff
        assert "processing" not in output
        assert "logging" not in output
        assert "pricing" not in output


# ---------------------------------------------------------------------------
# Task 5: _resolve_run_mode()
# ---------------------------------------------------------------------------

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


# ---------------------------------------------------------------------------
# Task 6: Display functions
# ---------------------------------------------------------------------------

from custom_analyser.orchestrator import (
    CostEstimate,
    PreflightResult,
    ProgressEvent,
    RunResult,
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
        from custom_analyser.cli import _display_preflight
        buf = StringIO()
        console = Console(file=buf, no_color=True, width=80)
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
        from custom_analyser.cli import _display_preflight
        buf = StringIO()
        console = Console(file=buf, no_color=True, width=80)
        preflight = _make_preflight()
        config = _make_config_mock()
        mode = RunMode(run_number=1, cli_flags={}, dry_run=False)

        _display_preflight(config, preflight, mode, console=console)
        output = buf.getvalue()

        assert "my_db.my_col" in output
        assert "100" in output

    def test_shows_model_and_cost(self):
        """Displays model and cost estimate."""
        from custom_analyser.cli import _display_preflight
        buf = StringIO()
        console = Console(file=buf, no_color=True, width=80)
        preflight = _make_preflight()
        config = _make_config_mock()
        mode = RunMode(run_number=1, cli_flags={}, dry_run=False)

        _display_preflight(config, preflight, mode, console=console)
        output = buf.getvalue()

        assert "claude-sonnet-4" in output
        assert "$0.45" in output

    def test_omits_cost_when_zero(self):
        """Cost line omitted when pricing rates are zero."""
        from custom_analyser.cli import _display_preflight
        buf = StringIO()
        console = Console(file=buf, no_color=True, width=80)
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
        from custom_analyser.cli import _display_preflight
        buf = StringIO()
        console = Console(file=buf, no_color=True, width=80)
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
        from custom_analyser.cli import _display_preflight
        buf = StringIO()
        console = Console(file=buf, no_color=True, width=80)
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
        from custom_analyser.cli import _display_preflight
        buf = StringIO()
        console = Console(file=buf, no_color=True, width=80)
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


# ---------------------------------------------------------------------------
# Task 6 continued: _display_final_summary
# ---------------------------------------------------------------------------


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
        from custom_analyser.cli import _display_final_summary
        buf = StringIO()
        console = Console(file=buf, no_color=True, width=80)
        config = _make_config_mock()
        result = _make_run_result(status="completed")

        _display_final_summary(config, result, None, console=console)
        output = buf.getvalue()

        assert "COMPLETE" in output
        assert "classification_v1" in output

    def test_shows_interrupted_header(self):
        """Interrupted run shows INTERRUPTED header + resume hint."""
        from custom_analyser.cli import _display_final_summary
        buf = StringIO()
        console = Console(file=buf, no_color=True, width=80)
        config = _make_config_mock()
        result = _make_run_result(status="interrupted")

        _display_final_summary(config, result, None, console=console)
        output = buf.getvalue()

        assert "INTERRUPTED" in output
        assert "--resume" in output

    def test_shows_result_counts(self):
        """Displays success, error, and skipped counts."""
        from custom_analyser.cli import _display_final_summary
        buf = StringIO()
        console = Console(file=buf, no_color=True, width=80)
        config = _make_config_mock()
        result = _make_run_result()

        _display_final_summary(config, result, None, console=console)
        output = buf.getvalue()

        assert "89" in output
        assert "1" in output  # error

    def test_shows_duration_and_rate(self):
        """Displays duration and docs/min rate."""
        from custom_analyser.cli import _display_final_summary
        buf = StringIO()
        console = Console(file=buf, no_color=True, width=80)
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
        from custom_analyser.cli import _display_final_summary
        buf = StringIO()
        console = Console(file=buf, no_color=True, width=80)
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
        from custom_analyser.cli import _display_final_summary
        buf = StringIO()
        console = Console(file=buf, no_color=True, width=80)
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
        from custom_analyser.cli import _display_final_summary
        buf = StringIO()
        console = Console(file=buf, no_color=True, width=80)
        config = _make_config_mock()
        result = _make_run_result()

        _display_final_summary(config, result, None, console=console)
        output = buf.getvalue()

        assert "AGGREGATION" not in output

    def test_shows_output_path(self):
        """Displays the output directory path."""
        from custom_analyser.cli import _display_final_summary
        buf = StringIO()
        console = Console(file=buf, no_color=True, width=80)
        config = _make_config_mock()
        result = _make_run_result()

        _display_final_summary(config, result, None, console=console)
        output = buf.getvalue()

        assert "output/classification_v1/run_1" in output

    def test_high_cardinality_field(self):
        """High-cardinality field shows unique count and design.md format."""
        from custom_analyser.cli import _display_final_summary
        buf = StringIO()
        console = Console(file=buf, no_color=True, width=80)
        config = _make_config_mock()
        result = _make_run_result()
        aggregation = _make_aggregation(
            field_discovery={
                "reasoning": {"count": 89, "percentage": 100.0, "unique_count": 89},
            },
            value_counts={},
            numeric_stats={},
        )

        _display_final_summary(config, result, aggregation, console=console)
        output = buf.getvalue()

        assert "reasoning" in output
        assert "89 unique" in output
        assert "high cardinality" in output
        assert "see output file" in output


# ---------------------------------------------------------------------------
# Task 7: ProgressDisplay
# ---------------------------------------------------------------------------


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
        from custom_analyser.cli import ProgressDisplay
        config = _make_config_mock()
        pd = ProgressDisplay(total=10, skipped=0, config=config)
        pd.update(_make_progress_event(status="success"))
        assert pd._success_count == 1

    def test_update_tracks_error_count(self):
        """update() increments error count on error events."""
        from custom_analyser.cli import ProgressDisplay
        config = _make_config_mock()
        pd = ProgressDisplay(total=10, skipped=0, config=config)
        pd.update(_make_progress_event(status="error", error_type="timeout"))
        assert pd._error_count == 1

    def test_update_accumulates_tokens(self):
        """update() accumulates token counts."""
        from custom_analyser.cli import ProgressDisplay
        config = _make_config_mock()
        pd = ProgressDisplay(total=10, skipped=0, config=config)
        pd.update(_make_progress_event(tokens={"input": 500, "output": 200}))
        pd.update(_make_progress_event(tokens={"input": 300, "output": 100}))
        assert pd._total_tokens["input"] == 800
        assert pd._total_tokens["output"] == 300

    def test_update_tracks_recent_events(self):
        """update() maintains deque of last 5 events."""
        from custom_analyser.cli import ProgressDisplay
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
        from custom_analyser.cli import ProgressDisplay
        config = _make_config_mock()
        pd = ProgressDisplay(total=100, skipped=45, config=config)
        assert pd._skipped == 45

    def test_context_manager(self):
        """ProgressDisplay works as context manager."""
        from custom_analyser.cli import ProgressDisplay
        config = _make_config_mock()
        pd = ProgressDisplay(total=10, skipped=0, config=config)
        pd.__enter__()
        pd.__exit__(None, None, None)


class TestMain:
    """main() integration — end-to-end with mocked orchestrator."""

    def test_config_file_not_found(self, capsys):
        """Missing config file prints clean error, no traceback."""
        from custom_analyser.cli import main
        with pytest.raises(SystemExit) as exc_info:
            main(["--config", "nonexistent.yaml"])
        assert exc_info.value.code != 0
        captured = capsys.readouterr()
        assert "not found" in captured.out.lower() or "not found" in captured.err.lower()

    def test_run_flag_without_modifier_errors(self, capsys):
        """--run N without --resume or --overwrite produces error."""
        from custom_analyser.cli import main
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
        from custom_analyser.cli import main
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
        from custom_analyser.cli import main
        from pydantic import ValidationError

        config_path = tmp_path / "config.yaml"
        config_path.write_text("bad: config")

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
        from custom_analyser.cli import main
        import pymongo.errors

        config_path = tmp_path / "config.yaml"
        config_path.write_text("test: config")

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
        from custom_analyser.cli import main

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

    def test_malformed_yaml_clean_message(self, tmp_path, capsys):
        """Malformed YAML shows clean error, no traceback."""
        from custom_analyser.cli import main

        config_path = tmp_path / "config.yaml"
        config_path.write_text("key: [invalid")

        with pytest.raises(SystemExit) as exc_info:
            main(["--config", str(config_path)])
        assert exc_info.value.code != 0
        captured = capsys.readouterr()
        assert "yaml" in captured.out.lower() or "parse" in captured.out.lower()

    def test_happy_path_calls_run_with_correct_args(self, tmp_path):
        """Normal flow calls orchestrator.run() with RunMode arguments."""
        from custom_analyser.cli import main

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
                    mock_orch.run.return_value = (
                        _make_run_result(),
                        _make_aggregation(),
                    )
                    with patch("custom_analyser.cli._display_preflight"):
                        with patch("custom_analyser.cli._confirm", return_value=True):
                            with patch("custom_analyser.cli.ProgressDisplay") as mock_pd:
                                mock_pd_inst = MagicMock()
                                mock_pd.return_value = mock_pd_inst
                                mock_pd_inst.__enter__ = MagicMock(return_value=mock_pd_inst)
                                mock_pd_inst.__exit__ = MagicMock(return_value=False)
                                with patch("custom_analyser.cli._display_final_summary"):
                                    main(["--config", str(config_path)])

                    # run() was called
                    mock_orch.run.assert_called_once()
                    call_kwargs = mock_orch.run.call_args
                    # First positional arg is run_number
                    assert call_kwargs[0][0] == 1
                    # close() always called
                    mock_orch.close.assert_called_once()
