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


def _confirm(message: str) -> bool:
    """Prompt user for [y/N] confirmation. Returns True only on y/Y."""
    response = input(f" {message} [y/N] ")
    return response.strip().lower() == "y"


def _display_config_diff(
    old_snapshot: dict, current_config: dict, *, console=None,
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
    from rich.console import Console
    console = console or Console()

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
