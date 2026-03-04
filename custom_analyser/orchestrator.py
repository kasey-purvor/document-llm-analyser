"""Pipeline coordination — pre-flight checks, concurrent document processing."""

from dataclasses import dataclass
from typing import Any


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
