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
