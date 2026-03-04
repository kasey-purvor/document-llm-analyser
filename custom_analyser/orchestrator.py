"""Pipeline coordination — pre-flight checks, concurrent document processing."""

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pymongo
import tiktoken

from custom_analyser.audit_client import AuditClient
from custom_analyser.config import Config
from custom_analyser.document_client import DocumentClient, FieldCoverage
from custom_analyser.prompt_builder import build_prompt
from custom_analyser.schema_validator import build_json_schema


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
