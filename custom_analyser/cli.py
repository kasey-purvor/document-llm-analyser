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


def _resolve_run_mode(
    version_status,
    args: argparse.Namespace,
    orchestrator,
    config,
    *,
    console=None,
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
    from rich.console import Console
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
