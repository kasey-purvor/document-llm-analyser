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
