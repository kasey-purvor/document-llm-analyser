"""Pipeline coordination — pre-flight checks, concurrent document processing."""

import os
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import pymongo

from custom_analyser.audit_client import AuditClient
from custom_analyser.config import Config
from custom_analyser.document_client import DocumentClient, FieldCoverage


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
