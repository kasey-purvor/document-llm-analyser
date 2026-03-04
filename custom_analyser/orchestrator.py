"""Pipeline coordination — pre-flight checks, concurrent document processing."""

import json
import logging
import os
import signal
import sys
import time
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable

import pymongo
import tiktoken
from rich.logging import RichHandler

from custom_analyser.audit_client import AuditClient
from custom_analyser.config import Config
from custom_analyser.document_client import DocumentClient, FieldCoverage
from custom_analyser.failure_detector import FailureDetector
from custom_analyser.llm_client import FatalProviderError, LLMError, create_provider
from custom_analyser.prompt_builder import build_prompt
from custom_analyser.rate_limiter import RateLimiter
from custom_analyser.response_parser import ParseError, RawLLMResponse, parse_response
from custom_analyser.result_aggregator import aggregate
from custom_analyser.result_writer import ResultWriter
from custom_analyser.schema_validator import (
    SchemaValidationError,
    build_json_schema,
    validate_response,
)


@dataclass
class CostEstimate:
    """Estimated tokens and cost from pre-flight sampling. See data.md 4.5.2."""

    sample_size: int
    avg_input_tokens: int
    estimated_output_tokens: int
    total_estimated_tokens: int
    estimated_cost: float


@dataclass
class VersionStatus:
    """Existing results detection for version management. See data.md 4.5.3."""

    has_existing_results: bool
    latest_run_number: int | None
    config_changed: bool
    next_run_number: int


@dataclass
class PreflightResult:
    """All data the CLI needs for the pre-flight display. See data.md 4.5."""

    document_count: int
    field_coverage: dict[str, Any]  # dict[str, FieldCoverage]
    cost_estimate: CostEstimate
    version_status: VersionStatus


@dataclass
class ProgressEvent:
    """Per-document completion event for live progress display. See data.md 4.6."""

    doc_id: str
    status: str
    duration_ms: int
    error_message: str | None
    error_type: str | None
    tokens: dict
    sequence_number: int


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


def _extract_fields_from_sample(document: dict, fields: list[str]) -> dict:
    """Extract configured fields from a raw MongoDB sample document.

    Dot-notation traversal. Returns None for missing keys.
    Separate from DocumentClient._extract_field to avoid coupling to private API.
    """
    result = {}
    for field_path in fields:
        parts = field_path.split(".")
        current = document
        for part in parts:
            if not isinstance(current, dict) or part not in current:
                current = None
                break
            current = current[part]
        result[field_path] = current
    return result


def _take(iterator, n):
    """Yield up to n items from an iterator."""
    for _ in range(n):
        try:
            yield next(iterator)
        except StopIteration:
            return


def _check_array_in_path(samples: list[dict], fields: list[str]) -> None:
    """Validate no arrays in mid-path positions across sample documents.

    Arrays at the terminal value are fine — only intermediate arrays are errors.
    This is tier 1 of the two-tier detection (see design.md Section 3).

    Raises:
        ValueError: If an array is found mid-path with a descriptive message.
    """
    for doc in samples:
        for field_path in fields:
            parts = field_path.split(".")
            current = doc
            for i, part in enumerate(parts[:-1]):
                if not isinstance(current, dict) or part not in current:
                    break
                current = current[part]
                if isinstance(current, list):
                    doc_id = str(doc.get("_id", "unknown"))
                    sub_path = ".".join(parts[: i + 1])
                    raise ValueError(
                        f"Array found at '{sub_path}' while traversing "
                        f"'{field_path}' in document {doc_id}. "
                        f"Array-in-path fields are not supported."
                    )


class Orchestrator:
    """Pipeline coordinator — wires leaf components into pre-flight and run phases.

    Constructor creates the MongoDB connection and internal clients.
    preflight() gathers data for the CLI's pre-flight display.
    run() processes documents with concurrent LLM calls.
    close() tears down the MongoDB connection.

    See architecture.md Section 2.5 for the CLI/Orchestrator separation.
    """

    def __init__(self, config: Config, config_yaml: str, *, base_dir: Path | None = None):
        self._config = config
        self._config_yaml = config_yaml
        self._analysis_hash = config.analysis_hash()
        self._base_dir = base_dir or Path.cwd()

        connection_uri = os.environ[config.database.connection_env_var]
        self._mongo_client = pymongo.MongoClient(connection_uri)
        db = self._mongo_client[config.database.name]
        self._doc_client = DocumentClient(db, config.database.collection)
        self._audit_client = AuditClient(db)
        self._audit_client.ensure_index()

    def close(self) -> None:
        """Close the MongoDB connection."""
        self._mongo_client.close()

    def preflight(self) -> PreflightResult:
        """Gather all data the CLI needs for the pre-flight summary.

        Steps: count documents, check field coverage, sample for validation
        and cost estimation, detect existing results, build VersionStatus.

        Raises:
            ValueError: If 0 documents match or array-in-path detected.
        """
        config = self._config
        query = config.selection.query

        # Count documents
        document_count = self._doc_client.count_documents(query)
        if document_count == 0:
            raise ValueError("No documents match the selection query")

        # Field coverage (server-side aggregation)
        coverage_list = self._doc_client.check_field_coverage(config.fields, query)
        field_coverage = {fc.field: fc for fc in coverage_list}

        # Sample for validation + cost estimation
        samples = self._doc_client.sample_documents(query, config.fields, limit=100)
        _check_array_in_path(samples, config.fields)

        # Build prompts for sample and count tokens
        json_schema = None
        if config.output_schema:
            json_schema = build_json_schema(config.output_schema)

        enc = tiktoken.get_encoding("cl100k_base")
        token_counts = []
        for sample in samples:
            source_fields = _extract_fields_from_sample(sample, config.fields)
            prompt = build_prompt(
                config.prompt, source_fields, config.field_format, json_schema
            )
            token_counts.append(len(enc.encode(prompt)))

        avg_input_tokens = (
            sum(token_counts) // len(token_counts) if token_counts else 0
        )
        estimated_output_tokens = config.llm.max_tokens or 500
        total_input = avg_input_tokens * document_count
        total_output = estimated_output_tokens * document_count

        cost_estimate = CostEstimate(
            sample_size=len(samples),
            avg_input_tokens=avg_input_tokens,
            estimated_output_tokens=estimated_output_tokens,
            total_estimated_tokens=total_input + total_output,
            estimated_cost=(
                total_input * config.pricing.input_per_million / 1_000_000
                + total_output * config.pricing.output_per_million / 1_000_000
            ),
        )

        # Version status
        existing = self._doc_client.detect_existing_results(
            config.analysis_key, query
        )
        if existing is None:
            version_status = VersionStatus(
                has_existing_results=False,
                latest_run_number=None,
                config_changed=False,
                next_run_number=1,
            )
        else:
            config_changed = existing.config_hash != self._analysis_hash
            version_status = VersionStatus(
                has_existing_results=True,
                latest_run_number=existing.latest_run_number,
                config_changed=config_changed,
                next_run_number=existing.latest_run_number + 1,
            )

        return PreflightResult(
            document_count=document_count,
            field_coverage=field_coverage,
            cost_estimate=cost_estimate,
            version_status=version_status,
        )

    def get_resume_statuses(self, run_key: str) -> dict[str, str | None]:
        """Get per-document processing status for resume mode.

        Thin wrapper around DocumentClient. Called by CLI only in resume mode.
        """
        return self._doc_client.get_resume_statuses(
            self._config.analysis_key, run_key, self._config.selection.query
        )

    def get_config_snapshot(self, run_number: int) -> dict | None:
        """Get the full config snapshot for a specific run.

        Used by CLI for resume config mismatch diff display.
        """
        return self._audit_client.get_config_snapshot(
            self._config.analysis_key, run_number
        )

    def get_run_metadata(self, run_number: int) -> dict | None:
        """Get run metadata for overwrite confirmation display."""
        return self._audit_client.get_run_metadata(
            self._config.analysis_key, run_number
        )

    def run(
        self,
        run_number: int,
        *,
        skip_doc_ids: set[str] | None = None,
        overwrite: bool = False,
        cli_flags: dict | None = None,
        resumed_from_run_number: int | None = None,
        on_progress: Callable[[ProgressEvent], None] | None = None,
    ) -> tuple[RunResult, dict | None]:
        """Process documents with concurrent LLM calls.

        All run-mode decisions are resolved by the CLI before calling this.

        Returns (RunResult, AggregationSummary or None).
        """
        config = self._config
        start_time = time.monotonic()

        # --- Setup ---
        provider = create_provider(config)
        rate_limiter = RateLimiter(config.processing.requests_per_minute)
        failure_detector = FailureDetector(
            config.processing.consecutive_failure_limit,
            config.processing.error_rate_window,
            config.processing.error_rate_threshold,
        )
        result_writer = ResultWriter(
            config.analysis_key, run_number, self._base_dir,
        )

        # Overwrite archive
        if overwrite:
            run_dir_path = (
                self._base_dir / "output" / config.analysis_key
                / f"run_{run_number}"
            )
            if run_dir_path.exists():
                timestamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
                archive_path = (
                    run_dir_path.parent
                    / f"run_{run_number}_archived_{timestamp}"
                )
                os.rename(str(run_dir_path), str(archive_path))

        run_dir = result_writer.setup_run_directory(self._config_yaml)

        # Logging
        logger = logging.getLogger("custom_analyser")
        file_handler = logging.FileHandler(run_dir / "run.log")
        file_handler.setLevel(getattr(logging, config.logging.file_level))
        file_handler.setFormatter(
            logging.Formatter("%(asctime)s [%(levelname)s] [%(name)s] %(message)s")
        )
        console_handler = RichHandler(
            level=getattr(logging, config.logging.console_level),
            show_path=False,
        )
        logger.addHandler(file_handler)
        logger.addHandler(console_handler)
        logger.setLevel(logging.DEBUG)

        # Version cap
        runs_to_unset = [f"run_{i}" for i in range(1, run_number - 2)]

        # JSON schema
        json_schema = None
        json_schema_str = None
        if config.output_schema:
            json_schema = build_json_schema(config.output_schema)
            json_schema_str = json_schema  # build_prompt expects the dict

        # Audit record
        original_config_snapshot = None
        if resumed_from_run_number is not None:
            original_config_snapshot = self._audit_client.get_config_snapshot(
                config.analysis_key, resumed_from_run_number,
            )
        self._audit_client.create_run_record({
            "analysis_key": config.analysis_key,
            "run_number": run_number,
            "config_hash": self._analysis_hash,
            "config_snapshot": config.model_dump(),
            "status": "running",
            "started_at": datetime.now(timezone.utc).strftime(
                "%Y-%m-%dT%H:%M:%SZ"
            ),
            "completed_at": None,
            "cli_flags": cli_flags or {},
            "counts": {"total": 0, "success": 0, "error": 0, "skipped": 0},
            "tokens": {"input": 0, "output": 0},
            "estimated_cost": 0.0,
            "duration_seconds": 0.0,
            "resumed_from_run_number": resumed_from_run_number,
            "original_config_snapshot": original_config_snapshot,
        })

        # --- SIGINT handling ---
        shutdown_event = threading.Event()
        original_sigint = signal.getsignal(signal.SIGINT)
        sigint_count = [0]

        def _sigint_handler(signum, frame):
            sigint_count[0] += 1
            if sigint_count[0] >= 2:
                sys.exit(1)
            shutdown_event.set()
            logger.warning("Shutdown requested — finishing in-flight documents")

        signal.signal(signal.SIGINT, _sigint_handler)

        # --- Worker function ---
        analysis_hash = self._analysis_hash
        analysis_key = config.analysis_key
        run_key = f"run_{run_number}"

        def worker(doc):
            """Process a single document. Returns ProgressEvent."""
            t0 = time.monotonic()
            full_prompt = build_prompt(
                config.prompt, doc.source_fields, config.field_format,
                json_schema_str,
            )

            error_type = None
            error_message = None
            retries = 0
            llm_response = None
            parsed = None

            max_attempts = config.processing.max_retries + 1
            for attempt in range(max_attempts):
                try:
                    rate_limiter.acquire()
                    llm_response = provider.send(full_prompt)
                    raw = RawLLMResponse(
                        doc_id=doc.doc_id,
                        content=llm_response.content,
                        finish_reason=llm_response.finish_reason,
                        input_tokens=llm_response.input_tokens,
                        output_tokens=llm_response.output_tokens,
                        model=llm_response.model,
                    )
                    parsed = parse_response(raw)
                    if json_schema:
                        validate_response(parsed.data, json_schema)
                    # Success
                    error_type = None
                    error_message = None
                    retries = attempt
                    break

                except FatalProviderError:
                    raise  # Propagates through future to main thread

                except LLMError as e:
                    error_type = e.error_type
                    error_message = e.message
                    retries = attempt
                    if not e.retriable or attempt == max_attempts - 1:
                        break
                    backoff = config.processing.backoff_seconds
                    sleep_time = backoff[min(attempt, len(backoff) - 1)]
                    time.sleep(sleep_time)

                except ParseError as e:
                    error_type = e.error_type
                    error_message = e.message
                    retries = attempt
                    if attempt == max_attempts - 1:
                        break
                    backoff = config.processing.backoff_seconds
                    sleep_time = backoff[min(attempt, len(backoff) - 1)]
                    time.sleep(sleep_time)

                except SchemaValidationError as e:
                    error_type = "validation_error"
                    error_message = e.message
                    retries = attempt
                    if attempt == max_attempts - 1:
                        break
                    backoff = config.processing.backoff_seconds
                    sleep_time = backoff[min(attempt, len(backoff) - 1)]
                    time.sleep(sleep_time)

            duration_ms = int((time.monotonic() - t0) * 1000)
            status = "success" if error_type is None else "error"
            tokens = {"input": 0, "output": 0}
            model = config.llm.model_id

            if llm_response is not None:
                tokens = {
                    "input": llm_response.input_tokens,
                    "output": llm_response.output_tokens,
                }
                model = llm_response.model

            now = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")

            # Build result dict (disk superset)
            result_dict = {
                "doc_id": doc.doc_id,
                "status": status,
                "result": parsed.data if parsed and status == "success" else None,
                "error": (
                    {
                        "type": error_type,
                        "message": error_message,
                        "retriable": error_type not in ("context_length_exceeded",),
                        "attempts": retries + 1,
                    }
                    if status == "error"
                    else None
                ),
                "processed_at": now,
                "config_hash": analysis_hash,
                "model": model,
                "tokens": tokens,
                "duration_ms": duration_ms,
                "retries": retries,
                "source_fields": doc.source_fields,
                "full_prompt": full_prompt,
            }

            # Write to disk (full dict including doc_id, source_fields, full_prompt)
            result_writer.write_result(doc.doc_id, result_dict)

            # Write to MongoDB (strip disk-only fields)
            mongo_result = {
                k: v
                for k, v in result_dict.items()
                if k not in ("doc_id", "source_fields", "full_prompt")
            }
            self._doc_client.write_result(
                doc.doc_id, analysis_key, run_key, mongo_result,
                runs_to_unset or None,
            )

            logger.info(
                "%s %s (%dms, %d tokens)",
                doc.doc_id, status, duration_ms,
                tokens["input"] + tokens["output"],
            )

            return ProgressEvent(
                doc_id=doc.doc_id,
                status=status,
                duration_ms=duration_ms,
                error_message=error_message,
                error_type=error_type,
                tokens=tokens,
                sequence_number=0,  # Assigned by main thread
            )

        # --- Fetch documents ---
        skip_list = list(skip_doc_ids) if skip_doc_ids else None
        documents = self._doc_client.fetch_documents(
            config.selection.query,
            config.fields,
            config.selection.limit,
            config.selection.random_sample,
            skip_list,
        )

        # --- Iterative dispatch ---
        successful_results = []
        success_count = 0
        error_count = 0
        total_tokens = {"input": 0, "output": 0}
        seq = 0
        fatal_condition = None
        run_status = "completed"

        try:
            with ThreadPoolExecutor(
                max_workers=config.processing.max_concurrent
            ) as executor:
                doc_iter = iter(documents)
                futures = {}

                # Fill initial batch
                for doc in _take(doc_iter, config.processing.max_concurrent):
                    futures[executor.submit(worker, doc)] = doc

                while futures:
                    # Wait for any future to complete
                    done_futures = set()
                    for future in as_completed(futures):
                        done_futures.add(future)
                        break  # Process one at a time for ordering control

                    for future in done_futures:
                        try:
                            event = future.result()
                        except FatalProviderError as e:
                            logger.error("Fatal provider error: %s", e.message)
                            run_status = "interrupted"
                            shutdown_event.set()
                            # Cancel remaining futures
                            for f in futures:
                                if f is not future:
                                    f.cancel()
                            del futures[future]
                            # Don't dispatch more
                            continue

                        seq += 1
                        event.sequence_number = seq
                        if on_progress:
                            on_progress(event)

                        # Track totals
                        total_tokens["input"] += event.tokens["input"]
                        total_tokens["output"] += event.tokens["output"]
                        if event.status == "success":
                            success_count += 1
                            # Collect the parsed result for aggregation
                            disk_path = (
                                run_dir / "results" / f"{event.doc_id}.json"
                            )
                            disk_data = json.loads(disk_path.read_text())
                            if disk_data["result"] is not None:
                                successful_results.append(disk_data["result"])
                        else:
                            error_count += 1

                        # Failure detection (main thread — not thread-safe, by design)
                        condition = failure_detector.record(
                            event.status, event.error_type,
                        )
                        if condition is not None:
                            logger.error(
                                "Fatal failure detected: %s", condition.reason,
                            )
                            fatal_condition = condition
                            run_status = "interrupted"
                            shutdown_event.set()

                        del futures[future]

                        # Dispatch next unless shutting down
                        if not shutdown_event.is_set():
                            try:
                                next_doc = next(doc_iter)
                                futures[executor.submit(worker, next_doc)] = (
                                    next_doc
                                )
                            except StopIteration:
                                pass

                    # If shutdown requested, let remaining in-flight finish
                    # but don't dispatch more
                    if shutdown_event.is_set() and not futures:
                        break

        finally:
            # --- Finalise ---
            signal.signal(signal.SIGINT, original_sigint)
            provider.close()

            # SIGINT sets shutdown_event but doesn't update run_status
            if shutdown_event.is_set() and run_status == "completed":
                run_status = "interrupted"

            skipped_count = len(skip_doc_ids) if skip_doc_ids else 0
            total_count = success_count + error_count
            duration = time.monotonic() - start_time
            total_cost = (
                total_tokens["input"] * config.pricing.input_per_million
                / 1_000_000
                + total_tokens["output"] * config.pricing.output_per_million
                / 1_000_000
            )

            # Aggregate
            aggregation = None
            if successful_results:
                aggregation = aggregate(
                    successful_results,
                    run_number,
                    total_count + skipped_count,
                    error_count,
                    config.aggregations,
                )
                result_writer.write_aggregation(aggregation)

            # Update audit
            self._audit_client.update_run_record(
                config.analysis_key,
                run_number,
                {
                    "status": run_status,
                    "completed_at": datetime.now(timezone.utc).strftime(
                        "%Y-%m-%dT%H:%M:%SZ"
                    ),
                    "counts": {
                        "total": total_count + skipped_count,
                        "success": success_count,
                        "error": error_count,
                        "skipped": skipped_count,
                    },
                    "tokens": total_tokens,
                    "estimated_cost": total_cost,
                    "duration_seconds": round(duration, 1),
                },
            )

            # Remove logging handlers
            logger.removeHandler(file_handler)
            logger.removeHandler(console_handler)
            file_handler.close()

        return RunResult(
            run_number=run_number,
            success_count=success_count,
            error_count=error_count,
            skipped_count=skipped_count,
            total_duration_seconds=round(duration, 1),
            total_tokens=total_tokens,
            total_cost=total_cost,
        ), aggregation
