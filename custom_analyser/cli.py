"""CLI interface — argument parsing, user interaction, console output."""

import argparse
import sys
import time
from collections import deque
from dataclasses import dataclass, field
from pathlib import Path

import dotenv
import pymongo.errors
import yaml
from pydantic import ValidationError
from yaml import YAMLError
from rich.console import Console

from custom_analyser.config import Config
from custom_analyser.orchestrator import Orchestrator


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


_OPERATIONAL_KEYS = frozenset({"processing", "logging", "pricing"})


def _display_config_diff(
    old_snapshot: dict, current_config: dict, *, console=None,
) -> None:
    """Display changed analysis-affecting config fields as before/after pairs.

    Compares two config dicts, filtering out operational keys (processing,
    logging, pricing) that don't affect analysis results.  Walks top-level
    keys. For nested dicts, compares the whole subtree.

    Args:
        old_snapshot: Previous run's config snapshot (from audit).
        current_config: Current config (model_dump or similar).
        console: Rich console for output (injectable for testing).
    """
    console = console or Console()

    all_keys = sorted(
        set(list(old_snapshot.keys()) + list(current_config.keys()))
        - _OPERATIONAL_KEYS
    )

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


def _display_preflight(
    config, preflight, run_mode: RunMode,
    *, console=None,
) -> None:
    """Render the pre-flight summary panel (design.md Section 11).

    Args:
        config: Validated Config object.
        preflight: PreflightResult from orchestrator.preflight().
        run_mode: Resolved RunMode.
        console: Rich console for output (injectable for testing).
    """
    from rich.panel import Panel
    from rich.table import Table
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


def _format_duration(seconds: float) -> str:
    """Format seconds as human-readable duration (e.g., '2m 45s')."""
    if seconds < 60:
        return f"{seconds:.1f}s"
    minutes = int(seconds // 60)
    secs = int(seconds % 60)
    return f"{minutes}m {secs:02d}s"


def _display_final_summary(
    config, run_result, aggregation: dict | None,
    *, console=None,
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
                uc = info.get("unique_count", count)
                console.print(
                    f" [bold]{field_name}[/bold] "
                    f"({uc} unique values, {count}/{success_count} — {pct:.0f}%):"
                )
                console.print(
                    "   \\[high cardinality - see output file]"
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
        from rich.progress import Progress, BarColumn, TextColumn
        from rich.text import Text as RichText
        from rich.panel import Panel as RichPanel
        from rich.console import Group
        from rich.live import Live

        self._RichText = RichText
        self._RichPanel = RichPanel
        self._Group = Group

        self._progress = Progress(
            TextColumn("[progress.description]{task.description}"),
            BarColumn(),
            TextColumn("{task.completed}/{task.total} ({task.percentage:.0f}%)"),
        )
        bar_total = skipped + total
        self._task_id = self._progress.add_task(
            "Progress", total=bar_total, completed=skipped,
        )

        self._live = Live(self._progress, refresh_per_second=4)

    def update(self, event) -> None:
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

        display = self._Group(
            self._progress,
            self._RichPanel(
                self._RichText(recent_text) if recent_text else self._RichText(""),
                title="Recent",
                expand=False,
            ),
            self._RichText(stats_line),
            self._RichText(cost_line),
        )
        self._live.update(display)

    def __enter__(self):
        self._start_time = time.monotonic()
        self._live.start()
        return self

    def __exit__(self, exc_type, exc_val, exc_tb):
        self._live.stop()
        return False


def main(argv: list[str] | None = None) -> None:
    """Top-level CLI sequence.

    Parse args → load config → apply overrides → construct orchestrator →
    preflight → resolve run mode → display → confirm/dry-run exit → run →
    final summary → close.

    Args:
        argv: Argument list. None = sys.argv[1:] (for testing).
    """
    dotenv.load_dotenv()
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

    except YAMLError as e:
        console.print(f"[red]Error:[/red] Malformed YAML in config file: {e}")
        sys.exit(1)

    except ValidationError as e:
        console.print(f"[red]Config error:[/red]\n{e}")
        sys.exit(1)

    except KeyError as e:
        console.print(f"[red]Error:[/red] Environment variable {e} not set")
        sys.exit(1)

    except ValueError as e:
        console.print(f"[red]Error:[/red] {e}")
        sys.exit(1)

    except pymongo.errors.ConnectionFailure as e:
        console.print(f"[red]Error:[/red] Could not connect to MongoDB: {e}")
        sys.exit(1)

    finally:
        if orchestrator is not None:
            orchestrator.close()
