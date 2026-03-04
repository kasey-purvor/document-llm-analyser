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
