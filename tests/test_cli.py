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
        console = Console(file=buf, force_terminal=True, width=80)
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
        console = Console(file=buf, force_terminal=True, width=80)
        _display_config_diff(old, new, console=console)
        output = buf.getvalue()
        assert "prompt" not in output

    def test_shows_added_field(self):
        """Fields in new but not old are shown."""
        from custom_analyser.cli import _display_config_diff
        old = {"prompt": "test"}
        new = {"prompt": "test", "output_schema": {"type": "string"}}
        buf = StringIO()
        console = Console(file=buf, force_terminal=True, width=80)
        _display_config_diff(old, new, console=console)
        output = buf.getvalue()
        assert "output_schema" in output

    def test_shows_removed_field(self):
        """Fields in old but not new are shown."""
        from custom_analyser.cli import _display_config_diff
        old = {"prompt": "test", "output_schema": {"type": "string"}}
        new = {"prompt": "test"}
        buf = StringIO()
        console = Console(file=buf, force_terminal=True, width=80)
        _display_config_diff(old, new, console=console)
        output = buf.getvalue()
        assert "output_schema" in output

    def test_nested_field_change(self):
        """Nested dict changes are shown (e.g., llm.model_id)."""
        from custom_analyser.cli import _display_config_diff
        old = {"llm": {"model_id": "gpt-4", "temperature": 0.0}}
        new = {"llm": {"model_id": "gpt-5", "temperature": 0.0}}
        buf = StringIO()
        console = Console(file=buf, force_terminal=True, width=80)
        _display_config_diff(old, new, console=console)
        output = buf.getvalue()
        assert "llm" in output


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
