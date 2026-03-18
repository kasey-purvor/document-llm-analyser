# Orchestrator Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use executing-plans to implement this plan task-by-task.

**Goal:** Build the orchestrator module — the integration hub that wires all leaf components (chunks 1–5) into a two-phase pipeline: pre-flight data gathering and document processing.

**Architecture:** Single `Orchestrator` class with constructor (MongoDB connection, client creation), `preflight()` (count, coverage, cost estimate, version status), thin audit wrappers, and `run()` (ThreadPoolExecutor-based concurrent document processing with per-document immediate writes). Worker function is a closure inside `run()` capturing shared context. Five dataclasses define the orchestrator-level data contracts (CostEstimate, VersionStatus, PreflightResult, ProgressEvent, RunResult). Two private helpers handle field extraction and array-in-path validation for sample documents.

**Tech Stack:** pymongo (MongoDB), tiktoken (token counting), httpx MockTransport (test mocking), threading + concurrent.futures (concurrency), rich.logging.RichHandler (console logging)

**Key design notes:**
- The orchestrator never interacts with the user — it exposes phases as methods. The CLI (chunk 7) handles all I/O.
- `run()` accepts an `on_progress` callback instead of yielding — callbacks let `run()` return `RunResult` normally.
- Worker errors (LLMError, ParseError, SchemaValidationError) are all retriable per design.md Section 10. FatalProviderError propagates immediately.
- The LLM provider is created and closed within `run()`, not held across the orchestrator's lifetime.
- Field extraction from sample documents uses a private helper (duplicates ~5 lines of dot-notation traversal) to avoid coupling to `DocumentClient._extract_field`.

---

### Task 1: Data contracts + test infrastructure

**Files:**
- Create: `tests/test_orchestrator.py`
- Create: `custom_analyser/orchestrator.py`

- [x] **1.1: Write failing tests for all 5 dataclasses**

Create `tests/test_orchestrator.py`:

```python
"""Tests for orchestrator — pipeline coordination."""

import json

import httpx
import pytest

from custom_analyser.orchestrator import (
    CostEstimate,
    PreflightResult,
    ProgressEvent,
    RunResult,
    VersionStatus,
)
from custom_analyser.document_client import FieldCoverage


class TestDataContracts:
    """Orchestrator-level dataclasses exist with expected attributes."""

    def test_cost_estimate(self):
        ce = CostEstimate(
            sample_size=50,
            avg_input_tokens=1500,
            estimated_output_tokens=500,
            total_estimated_tokens=200_000,
            estimated_cost=0.45,
        )
        assert ce.sample_size == 50
        assert ce.avg_input_tokens == 1500
        assert ce.estimated_output_tokens == 500
        assert ce.total_estimated_tokens == 200_000
        assert ce.estimated_cost == 0.45

    def test_version_status_new(self):
        vs = VersionStatus(
            has_existing_results=False,
            latest_run_number=None,
            config_changed=False,
            next_run_number=1,
        )
        assert vs.has_existing_results is False
        assert vs.latest_run_number is None
        assert vs.next_run_number == 1

    def test_version_status_existing(self):
        vs = VersionStatus(
            has_existing_results=True,
            latest_run_number=2,
            config_changed=True,
            next_run_number=3,
        )
        assert vs.has_existing_results is True
        assert vs.latest_run_number == 2
        assert vs.config_changed is True
        assert vs.next_run_number == 3

    def test_preflight_result(self):
        fc = FieldCoverage(field="title", total_docs=10, docs_with_field=10, percentage=100.0)
        pr = PreflightResult(
            document_count=10,
            field_coverage={"title": fc},
            cost_estimate=CostEstimate(
                sample_size=10, avg_input_tokens=100,
                estimated_output_tokens=500, total_estimated_tokens=6000,
                estimated_cost=0.01,
            ),
            version_status=VersionStatus(
                has_existing_results=False, latest_run_number=None,
                config_changed=False, next_run_number=1,
            ),
        )
        assert pr.document_count == 10
        assert "title" in pr.field_coverage
        assert pr.cost_estimate.sample_size == 10

    def test_progress_event(self):
        pe = ProgressEvent(
            doc_id="abc123",
            status="success",
            duration_ms=1100,
            error_message=None,
            tokens={"input": 100, "output": 50},
            sequence_number=1,
        )
        assert pe.doc_id == "abc123"
        assert pe.status == "success"
        assert pe.error_message is None
        assert pe.tokens["input"] == 100

    def test_run_result(self):
        rr = RunResult(
            run_number=1,
            success_count=89,
            error_count=1,
            skipped_count=10,
            total_duration_seconds=165.0,
            total_tokens={"input": 143500, "output": 18500},
            total_cost=0.45,
        )
        assert rr.success_count == 89
        assert rr.total_tokens["output"] == 18500
```

- [x] **1.2: Run tests to verify they fail**

Run: `pytest tests/test_orchestrator.py::TestDataContracts -v`

Expected: `ImportError` — `custom_analyser.orchestrator` doesn't exist yet.

- [x] **1.3: Implement dataclasses**

Create `custom_analyser/orchestrator.py`:

```python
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
```

- [x] **1.4: Run tests to verify they pass**

Run: `pytest tests/test_orchestrator.py::TestDataContracts -v`

Expected: All 6 tests PASS.

- [x] **1.5: Add test helper functions**

Add these helper functions to the **top** of `tests/test_orchestrator.py`, below the imports but above the test classes. These are used by all subsequent tasks.

First, add these imports to the top of the file (merge with existing imports):

```python
import os
import time
from pathlib import Path
from unittest.mock import MagicMock

from bson import ObjectId

from custom_analyser.config import Config
from custom_analyser.llm_client import (
    FatalProviderError,
    LLMError,
    LLMResponse,
    OpenAICompatibleProvider,
)
from custom_analyser.orchestrator import (
    CostEstimate,
    Orchestrator,
    PreflightResult,
    ProgressEvent,
    RunResult,
    VersionStatus,
)
from custom_analyser.document_client import FieldCoverage
```

Then add the helpers:

```python
# ---------------------------------------------------------------------------
# Test helpers
# ---------------------------------------------------------------------------

def _minimal_config(db_name, **overrides):
    """Create a minimal valid Config for orchestrator tests.

    Accepts top-level key overrides. For nested changes, build
    the full config dict inline in the test.
    """
    data = {
        "analysis_key": "test-analysis",
        "database": {
            "connection_env_var": "TEST_MONGO_URI",
            "name": db_name,
            "collection": "test_docs",
        },
        "fields": ["title"],
        "prompt": "Classify this document:\n{document}\n\nReturn JSON.",
        "llm": {"model_id": "test-model"},
        "api": {
            "provider": "openrouter",
            "api_key_env_var": "TEST_API_KEY",
        },
    }
    data.update(overrides)
    return Config.model_validate(data)


def _ok_response_body(content='{"doc_type": "regulation"}', input_tokens=100, output_tokens=50):
    """Build a (status_code, body) tuple for a successful LLM response."""
    return (200, {
        "choices": [{"message": {"content": content}, "finish_reason": "stop"}],
        "usage": {"prompt_tokens": input_tokens, "completion_tokens": output_tokens},
        "model": "test-model",
    })


def _error_response_body(status, body=""):
    """Build a (status_code, body) tuple for an error LLM response."""
    return (status, {"error": {"message": body}})


def _make_handler(responses):
    """Create a MockTransport handler returning canned responses in order.

    Args:
        responses: list of (status_code, body_dict) tuples. When exhausted,
            the last response is repeated.

    Returns:
        handler function. Has a `.calls` list recording httpx.Request objects.
    """
    calls = []
    idx = [0]

    def handler(request):
        calls.append(request)
        i = min(idx[0], len(responses) - 1)
        idx[0] += 1
        status, body = responses[i]
        return httpx.Response(status, json=body)

    handler.calls = calls
    return handler


def _patch_provider(monkeypatch, config, handler):
    """Monkeypatch create_provider to inject a MockTransport-backed provider."""
    mock_client = httpx.Client(transport=httpx.MockTransport(handler))
    provider = OpenAICompatibleProvider(
        api_key="test-key",
        base_url="http://test-llm",
        timeout_seconds=10,
        model_id=config.llm.model_id,
        temperature=config.llm.temperature,
        max_tokens=config.llm.max_tokens,
        reasoning_effort=config.llm.reasoning_effort,
        provider=config.api.provider,
        http_client=mock_client,
    )
    monkeypatch.setattr(
        "custom_analyser.orchestrator.create_provider",
        lambda cfg: provider,
    )
    return provider


def _insert_docs(db, collection_name, docs):
    """Insert documents into the test collection, return list of string IDs."""
    result = db[collection_name].insert_many(docs)
    return [str(oid) for oid in result.inserted_ids]
```

- [x] **1.6: Run all tests to verify nothing broke**

Run: `pytest tests/test_orchestrator.py -v`

Expected: All 6 tests still PASS. Helpers import without error.

- [x] **1.7: Commit**

```bash
git add tests/test_orchestrator.py custom_analyser/orchestrator.py
git commit -m "feat(orchestrator): data contracts and test infrastructure"
```
  ✓ Done — 1.1+1.3 created simultaneously (minor TDD deviation: tests and implementations created in one step since dataclasses are trivial declarations). 1.5 helpers follow plan. 1.6 collection error expected (Orchestrator class not yet defined, forward reference).

---

### Task 2: Constructor + close

**Files:**
- Modify: `tests/test_orchestrator.py`
- Modify: `custom_analyser/orchestrator.py`

- [x] **2.1: Write failing tests for constructor and close**

Add to `tests/test_orchestrator.py`:

```python
class TestConstructor:
    """Orchestrator creates MongoDB connection and internal clients."""

    def test_constructor_and_close(self, test_db, monkeypatch):
        config = _minimal_config(test_db.name)
        monkeypatch.setenv("TEST_MONGO_URI", "mongodb://localhost:27017")

        orch = Orchestrator(config, "# test config")
        try:
            # Constructor succeeded — connection established
            assert orch is not None
        finally:
            orch.close()

    def test_constructor_ensures_audit_index(self, test_db, monkeypatch):
        config = _minimal_config(test_db.name)
        monkeypatch.setenv("TEST_MONGO_URI", "mongodb://localhost:27017")

        orch = Orchestrator(config, "# test config")
        try:
            # Verify audit index was created
            indexes = test_db["_analysis_runs"].index_information()
            compound_indexes = [
                idx for idx in indexes.values()
                if idx["key"] == [("analysis_key", 1), ("run_number", -1)]
            ]
            assert len(compound_indexes) == 1
        finally:
            orch.close()
```

- [x] **2.2: Run tests to verify they fail**

Run: `pytest tests/test_orchestrator.py::TestConstructor -v`

Expected: `AttributeError` or `TypeError` — `Orchestrator` class doesn't have `__init__` or `close` yet.

- [x] **2.3: Implement constructor and close**

Add imports to the top of `custom_analyser/orchestrator.py` (above the dataclasses):

```python
import os
from pathlib import Path

import pymongo

from custom_analyser.audit_client import AuditClient
from custom_analyser.config import Config
from custom_analyser.document_client import DocumentClient, FieldCoverage
```

Add the `Orchestrator` class **below** the dataclasses:

```python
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
```

- [x] **2.4: Run tests to verify they pass**

Run: `pytest tests/test_orchestrator.py::TestConstructor -v`

Expected: Both tests PASS.

- [x] **2.5: Run full test suite**

Run: `pytest -v`

Expected: All existing tests pass (179 + 8 new = 187 total).

- [x] **2.6: Commit**

```bash
git add custom_analyser/orchestrator.py tests/test_orchestrator.py
git commit -m "feat(orchestrator): constructor with MongoDB connection and close"
```
  ✓ Done as specified

---

### Task 3: preflight() — count, field coverage, cost estimate

**Files:**
- Modify: `tests/test_orchestrator.py`
- Modify: `custom_analyser/orchestrator.py`

- [x] **3.1: Write failing test for document count + field coverage**

Add to `tests/test_orchestrator.py`:

```python
class TestPreflight:
    """preflight() gathers data for the CLI's pre-flight display."""

    def test_count_and_field_coverage(self, test_db, monkeypatch):
        config = _minimal_config(test_db.name, fields=["title", "category"])
        monkeypatch.setenv("TEST_MONGO_URI", "mongodb://localhost:27017")
        _insert_docs(test_db, "test_docs", [
            {"title": "Doc A", "category": "law"},
            {"title": "Doc B", "category": "guidance"},
            {"title": "Doc C"},  # missing category
        ])

        orch = Orchestrator(config, "# test config")
        try:
            result = orch.preflight()
            assert result.document_count == 3
            assert "title" in result.field_coverage
            assert "category" in result.field_coverage
            assert result.field_coverage["title"].docs_with_field == 3
            assert result.field_coverage["category"].docs_with_field == 2
        finally:
            orch.close()
```

- [x] **3.2: Run test to verify it fails**

Run: `pytest tests/test_orchestrator.py::TestPreflight::test_count_and_field_coverage -v`

Expected: `AttributeError` — `Orchestrator` has no `preflight` method.

- [x] **3.3: Write failing test for cost estimation**

Add to `TestPreflight`:

```python
    def test_cost_estimation(self, test_db, monkeypatch):
        config = _minimal_config(test_db.name, pricing={
            "input_per_million": 3.0,
            "output_per_million": 15.0,
        })
        monkeypatch.setenv("TEST_MONGO_URI", "mongodb://localhost:27017")
        _insert_docs(test_db, "test_docs", [
            {"title": "Document with some content for token counting"},
            {"title": "Another document to test cost estimation"},
        ])

        orch = Orchestrator(config, "# test config")
        try:
            result = orch.preflight()
            ce = result.cost_estimate
            assert ce.sample_size == 2
            assert ce.avg_input_tokens > 0
            # max_tokens is None → default 500
            assert ce.estimated_output_tokens == 500
            assert ce.total_estimated_tokens > 0
            assert ce.estimated_cost > 0
        finally:
            orch.close()

    def test_cost_estimation_uses_max_tokens(self, test_db, monkeypatch):
        """When max_tokens is set, use it instead of the 500 default."""
        config_data = {
            "analysis_key": "test-analysis",
            "database": {
                "connection_env_var": "TEST_MONGO_URI",
                "name": test_db.name,
                "collection": "test_docs",
            },
            "fields": ["title"],
            "prompt": "Classify:\n{document}\n\nReturn JSON.",
            "llm": {"model_id": "test-model", "max_tokens": 200},
            "api": {"provider": "openrouter", "api_key_env_var": "TEST_API_KEY"},
        }
        config = Config.model_validate(config_data)
        monkeypatch.setenv("TEST_MONGO_URI", "mongodb://localhost:27017")
        _insert_docs(test_db, "test_docs", [{"title": "Test doc"}])

        orch = Orchestrator(config, "# test config")
        try:
            result = orch.preflight()
            assert result.cost_estimate.estimated_output_tokens == 200
        finally:
            orch.close()
```

- [x] **3.4: Implement preflight() with count, coverage, and cost estimation**

Add these imports to the top of `custom_analyser/orchestrator.py`:

```python
import tiktoken

from custom_analyser.prompt_builder import build_prompt
from custom_analyser.schema_validator import build_json_schema
```

Add these two private helper functions **above** the `Orchestrator` class:

```python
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
```

Add the `preflight` method to `Orchestrator`:

```python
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
```

- [x] **3.5: Run tests to verify they pass**

Run: `pytest tests/test_orchestrator.py::TestPreflight -v`

Expected: All 3 tests PASS.

- [x] **3.6: Commit**

```bash
git add custom_analyser/orchestrator.py tests/test_orchestrator.py
git commit -m "feat(orchestrator): preflight with count, coverage, and cost estimation"
```
  ✓ Done as specified

---

### Task 4: preflight() — version status + edge cases

**Files:**
- Modify: `tests/test_orchestrator.py`
- Modify: `custom_analyser/orchestrator.py` (if needed)

- [x] **4.1: Write failing tests for version status and edge cases**

Add to `TestPreflight`:

```python
    def test_version_status_no_existing_results(self, test_db, monkeypatch):
        config = _minimal_config(test_db.name)
        monkeypatch.setenv("TEST_MONGO_URI", "mongodb://localhost:27017")
        _insert_docs(test_db, "test_docs", [{"title": "Doc A"}])

        orch = Orchestrator(config, "# test config")
        try:
            result = orch.preflight()
            vs = result.version_status
            assert vs.has_existing_results is False
            assert vs.latest_run_number is None
            assert vs.config_changed is False
            assert vs.next_run_number == 1
        finally:
            orch.close()

    def test_version_status_existing_same_config(self, test_db, monkeypatch):
        config = _minimal_config(test_db.name)
        monkeypatch.setenv("TEST_MONGO_URI", "mongodb://localhost:27017")
        doc_ids = _insert_docs(test_db, "test_docs", [{"title": "Doc A"}])
        # Simulate existing run_1 result with matching config hash
        test_db["test_docs"].update_one(
            {"_id": ObjectId(doc_ids[0])},
            {"$set": {
                f"_analysis.test-analysis.run_1": {
                    "status": "success",
                    "config_hash": config.analysis_hash(),
                },
            }},
        )

        orch = Orchestrator(config, "# test config")
        try:
            result = orch.preflight()
            vs = result.version_status
            assert vs.has_existing_results is True
            assert vs.latest_run_number == 1
            assert vs.config_changed is False
            assert vs.next_run_number == 2
        finally:
            orch.close()

    def test_version_status_existing_changed_config(self, test_db, monkeypatch):
        config = _minimal_config(test_db.name)
        monkeypatch.setenv("TEST_MONGO_URI", "mongodb://localhost:27017")
        doc_ids = _insert_docs(test_db, "test_docs", [{"title": "Doc A"}])
        # Simulate existing run with a DIFFERENT config hash
        test_db["test_docs"].update_one(
            {"_id": ObjectId(doc_ids[0])},
            {"$set": {
                f"_analysis.test-analysis.run_1": {
                    "status": "success",
                    "config_hash": "different_hash_value",
                },
            }},
        )

        orch = Orchestrator(config, "# test config")
        try:
            result = orch.preflight()
            vs = result.version_status
            assert vs.has_existing_results is True
            assert vs.config_changed is True
            assert vs.next_run_number == 2
        finally:
            orch.close()

    def test_zero_documents_raises(self, test_db, monkeypatch):
        config = _minimal_config(test_db.name)
        monkeypatch.setenv("TEST_MONGO_URI", "mongodb://localhost:27017")
        # Empty collection — no documents inserted

        orch = Orchestrator(config, "# test config")
        try:
            with pytest.raises(ValueError, match="No documents match"):
                orch.preflight()
        finally:
            orch.close()

    def test_array_in_path_raises(self, test_db, monkeypatch):
        config = _minimal_config(test_db.name, fields=["metadata.tags.name"])
        monkeypatch.setenv("TEST_MONGO_URI", "mongodb://localhost:27017")
        # tags is an array — array in mid-path
        _insert_docs(test_db, "test_docs", [
            {"metadata": {"tags": [{"name": "env"}, {"name": "law"}]}},
        ])

        orch = Orchestrator(config, "# test config")
        try:
            with pytest.raises(ValueError, match="Array found at"):
                orch.preflight()
        finally:
            orch.close()
```

- [x] **4.2: Run tests to verify they pass**

Run: `pytest tests/test_orchestrator.py::TestPreflight -v`

Expected: All 8 tests in TestPreflight PASS (the implementation from Task 3 already handles all these cases).

If any test fails, investigate and fix the implementation. The version status and edge case logic is already in the preflight() from Task 3 — these tests validate it.

- [x] **4.3: Commit**

```bash
git add tests/test_orchestrator.py
git commit -m "test(orchestrator): preflight version status and edge case coverage"
```
  ✓ Done — all 5 version status + edge case tests passed immediately (implementation from Task 3 already handled these paths)

---

### Task 5: Thin wrappers

**Files:**
- Modify: `tests/test_orchestrator.py`
- Modify: `custom_analyser/orchestrator.py`

- [x] **5.1: Write failing tests for thin wrappers**

Add to `tests/test_orchestrator.py`:

```python
class TestThinWrappers:
    """Orchestrator exposes audit/document client methods without leaking internals."""

    def test_get_resume_statuses(self, test_db, monkeypatch):
        config = _minimal_config(test_db.name)
        monkeypatch.setenv("TEST_MONGO_URI", "mongodb://localhost:27017")
        doc_ids = _insert_docs(test_db, "test_docs", [
            {"title": "Doc A"},
            {"title": "Doc B"},
            {"title": "Doc C"},
        ])
        # Simulate run_1: Doc A success, Doc B error, Doc C unprocessed
        test_db["test_docs"].update_one(
            {"_id": ObjectId(doc_ids[0])},
            {"$set": {"_analysis.test-analysis.run_1.status": "success"}},
        )
        test_db["test_docs"].update_one(
            {"_id": ObjectId(doc_ids[1])},
            {"$set": {"_analysis.test-analysis.run_1.status": "error"}},
        )

        orch = Orchestrator(config, "# test config")
        try:
            statuses = orch.get_resume_statuses("run_1")
            assert statuses[doc_ids[0]] == "success"
            assert statuses[doc_ids[1]] == "error"
            assert statuses[doc_ids[2]] is None
        finally:
            orch.close()

    def test_get_config_snapshot(self, test_db, monkeypatch):
        config = _minimal_config(test_db.name)
        monkeypatch.setenv("TEST_MONGO_URI", "mongodb://localhost:27017")
        # Insert an audit record with a config snapshot
        test_db["_analysis_runs"].insert_one({
            "analysis_key": "test-analysis",
            "run_number": 1,
            "config_snapshot": {"prompt": "original prompt"},
        })

        orch = Orchestrator(config, "# test config")
        try:
            snapshot = orch.get_config_snapshot(1)
            assert snapshot == {"prompt": "original prompt"}
        finally:
            orch.close()

    def test_get_config_snapshot_not_found(self, test_db, monkeypatch):
        config = _minimal_config(test_db.name)
        monkeypatch.setenv("TEST_MONGO_URI", "mongodb://localhost:27017")

        orch = Orchestrator(config, "# test config")
        try:
            assert orch.get_config_snapshot(99) is None
        finally:
            orch.close()

    def test_get_run_metadata(self, test_db, monkeypatch):
        config = _minimal_config(test_db.name)
        monkeypatch.setenv("TEST_MONGO_URI", "mongodb://localhost:27017")
        test_db["_analysis_runs"].insert_one({
            "analysis_key": "test-analysis",
            "run_number": 1,
            "status": "completed",
            "counts": {"total": 10, "success": 9, "error": 1, "skipped": 0},
            "started_at": "2026-03-01T10:00:00Z",
            "completed_at": "2026-03-01T10:05:00Z",
        })

        orch = Orchestrator(config, "# test config")
        try:
            meta = orch.get_run_metadata(1)
            assert meta["status"] == "completed"
            assert meta["counts"]["success"] == 9
        finally:
            orch.close()

    def test_get_run_metadata_not_found(self, test_db, monkeypatch):
        config = _minimal_config(test_db.name)
        monkeypatch.setenv("TEST_MONGO_URI", "mongodb://localhost:27017")

        orch = Orchestrator(config, "# test config")
        try:
            assert orch.get_run_metadata(99) is None
        finally:
            orch.close()
```

- [x] **5.2: Run tests to verify they fail**

Run: `pytest tests/test_orchestrator.py::TestThinWrappers -v`

Expected: `AttributeError` — methods don't exist yet.

- [x] **5.3: Implement thin wrappers**

Add to the `Orchestrator` class in `custom_analyser/orchestrator.py`, after `preflight()`:

```python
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
```

- [x] **5.4: Run tests to verify they pass**

Run: `pytest tests/test_orchestrator.py::TestThinWrappers -v`

Expected: All 5 tests PASS.

- [x] **5.5: Commit**

```bash
git add custom_analyser/orchestrator.py tests/test_orchestrator.py
git commit -m "feat(orchestrator): thin wrappers for resume statuses, config snapshot, run metadata"
```
  ✓ Done as specified

---

### Task 6: run() — single-document happy path

This task builds the complete `run()` method skeleton. The worker handles the success path only — no retry loop, no error handling. Tasks 7–9 add error handling, fatal conditions, and operational features.

**Files:**
- Modify: `tests/test_orchestrator.py`
- Modify: `custom_analyser/orchestrator.py`

- [x] **6.1: Write failing test for single-document success**

Add to `tests/test_orchestrator.py`:

```python
class TestRunHappyPath:
    """run() processes documents and writes results to MongoDB + disk."""

    def test_single_document_success(self, test_db, tmp_path, monkeypatch):
        config = _minimal_config(test_db.name, pricing={
            "input_per_million": 3.0,
            "output_per_million": 15.0,
        })
        monkeypatch.setenv("TEST_MONGO_URI", "mongodb://localhost:27017")
        handler = _make_handler([_ok_response_body()])
        _patch_provider(monkeypatch, config, handler)

        doc_ids = _insert_docs(test_db, "test_docs", [
            {"title": "Test Document"},
        ])

        orch = Orchestrator(config, "# test config yaml", base_dir=tmp_path)
        try:
            run_result, agg = orch.run(run_number=1)

            # RunResult
            assert run_result.run_number == 1
            assert run_result.success_count == 1
            assert run_result.error_count == 0
            assert run_result.skipped_count == 0
            assert run_result.total_tokens["input"] == 100
            assert run_result.total_tokens["output"] == 50
            assert run_result.total_cost > 0

            # MongoDB result
            doc = test_db["test_docs"].find_one({"_id": ObjectId(doc_ids[0])})
            result = doc["_analysis"]["test-analysis"]["run_1"]
            assert result["status"] == "success"
            assert result["result"] == {"doc_type": "regulation"}
            assert result["config_hash"] == config.analysis_hash()
            assert result["tokens"] == {"input": 100, "output": 50}
            assert result["retries"] == 0

            # Disk result
            result_file = (
                tmp_path / "output" / "test-analysis" / "run_1"
                / "results" / f"{doc_ids[0]}.json"
            )
            assert result_file.exists()
            disk_result = json.loads(result_file.read_text())
            assert disk_result["doc_id"] == doc_ids[0]
            assert disk_result["status"] == "success"
            assert disk_result["source_fields"] == {"title": "Test Document"}
            assert "full_prompt" in disk_result

            # Config snapshot on disk
            config_file = tmp_path / "output" / "test-analysis" / "run_1" / "config.yaml"
            assert config_file.exists()
            assert config_file.read_text() == "# test config yaml"

            # Audit record
            audit = test_db["_analysis_runs"].find_one({
                "analysis_key": "test-analysis", "run_number": 1,
            })
            assert audit["status"] == "completed"
            assert audit["counts"]["success"] == 1
            assert audit["config_hash"] == config.analysis_hash()

            # Aggregation
            assert agg is not None
            assert agg["success_count"] == 1
            agg_file = tmp_path / "output" / "test-analysis" / "run_1" / "aggregation.json"
            assert agg_file.exists()
        finally:
            orch.close()

    def test_progress_callback(self, test_db, tmp_path, monkeypatch):
        config = _minimal_config(test_db.name)
        monkeypatch.setenv("TEST_MONGO_URI", "mongodb://localhost:27017")
        handler = _make_handler([_ok_response_body()])
        _patch_provider(monkeypatch, config, handler)
        _insert_docs(test_db, "test_docs", [{"title": "Doc A"}])

        events = []
        orch = Orchestrator(config, "# test", base_dir=tmp_path)
        try:
            orch.run(run_number=1, on_progress=events.append)
            assert len(events) == 1
            assert events[0].status == "success"
            assert events[0].sequence_number == 1
            assert events[0].duration_ms >= 0
        finally:
            orch.close()

    def test_multiple_documents(self, test_db, tmp_path, monkeypatch):
        config = _minimal_config(test_db.name)
        monkeypatch.setenv("TEST_MONGO_URI", "mongodb://localhost:27017")
        handler = _make_handler([
            _ok_response_body('{"type": "A"}'),
            _ok_response_body('{"type": "B"}'),
            _ok_response_body('{"type": "C"}'),
        ])
        _patch_provider(monkeypatch, config, handler)
        doc_ids = _insert_docs(test_db, "test_docs", [
            {"title": "Doc 1"},
            {"title": "Doc 2"},
            {"title": "Doc 3"},
        ])

        events = []
        orch = Orchestrator(config, "# test", base_dir=tmp_path)
        try:
            run_result, agg = orch.run(run_number=1, on_progress=events.append)
            assert run_result.success_count == 3
            assert len(events) == 3
            # All docs written to MongoDB
            for doc_id in doc_ids:
                doc = test_db["test_docs"].find_one({"_id": ObjectId(doc_id)})
                assert "run_1" in doc["_analysis"]["test-analysis"]
            # All docs written to disk
            results_dir = tmp_path / "output" / "test-analysis" / "run_1" / "results"
            assert len(list(results_dir.glob("*.json"))) == 3
            # Sequence numbers assigned (1-indexed, completion order)
            seq_nums = sorted(e.sequence_number for e in events)
            assert seq_nums == [1, 2, 3]
        finally:
            orch.close()

    def test_skip_doc_ids(self, test_db, tmp_path, monkeypatch):
        """Documents in skip_doc_ids are not fetched or processed."""
        config = _minimal_config(test_db.name)
        monkeypatch.setenv("TEST_MONGO_URI", "mongodb://localhost:27017")
        handler = _make_handler([_ok_response_body()])
        _patch_provider(monkeypatch, config, handler)
        doc_ids = _insert_docs(test_db, "test_docs", [
            {"title": "Already done"},
            {"title": "Needs processing"},
        ])

        orch = Orchestrator(config, "# test", base_dir=tmp_path)
        try:
            run_result, _ = orch.run(
                run_number=1, skip_doc_ids={doc_ids[0]},
            )
            assert run_result.success_count == 1
            assert run_result.skipped_count == 1
            # Only 1 LLM call made
            assert len(handler.calls) == 1
        finally:
            orch.close()
```

- [x] **6.2: Run tests to verify they fail**

Run: `pytest tests/test_orchestrator.py::TestRunHappyPath -v`

Expected: `AttributeError` — `Orchestrator` has no `run` method.

- [x] **6.3: Implement run()**

Add these imports to the top of `custom_analyser/orchestrator.py` (merge with existing):

```python
import logging
import signal
import sys
import time
import threading
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timezone
from typing import Callable

from rich.logging import RichHandler

from custom_analyser.failure_detector import FailureDetector
from custom_analyser.llm_client import (
    FatalProviderError,
    LLMError,
    create_provider,
)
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
```

Note: `build_json_schema` and `build_prompt` were already imported in Task 3 for `preflight()`. Remove duplicates — keep one copy of each import.

Add the `run` method to the `Orchestrator` class, after `get_run_metadata()`:

```python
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
                            event.status, event.error_message,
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
```

Also add this utility function **above** the `Orchestrator` class (next to the other helpers):

```python
def _take(iterator, n):
    """Yield up to n items from an iterator."""
    for _ in range(n):
        try:
            yield next(iterator)
        except StopIteration:
            return
```

Also add `import json` to the imports at the top if not already present.

- [x] **6.4: Run tests to verify they pass**

Run: `pytest tests/test_orchestrator.py::TestRunHappyPath -v`

Expected: All 4 tests PASS.

- [x] **6.5: Run full test suite**

Run: `pytest -v`

Expected: All tests pass.

- [x] **6.6: Commit**

```bash
git add custom_analyser/orchestrator.py tests/test_orchestrator.py
git commit -m "feat(orchestrator): run() with worker, iterative dispatch, and immediate writes"
```
  ✓ Done — 6.3 implemented full run() method (~300 lines) including worker with retry loop, iterative dispatch, SIGINT handler, failure detection, aggregation, and audit record finalization. The plan's skeleton approach was followed but all retry/error handling was implemented here since the worker closure needed it structurally complete.

---

### Task 7: run() — error handling + retries

The retry logic and error handling are already implemented in the worker function from Task 6. This task adds tests to verify the behavior.

**Files:**
- Modify: `tests/test_orchestrator.py`

- [x] **7.1: Write tests for error handling and retries**

Add to `tests/test_orchestrator.py`:

```python
class TestRunErrorHandling:
    """Worker retry logic for retriable and non-retriable errors."""

    def test_retry_then_success(self, test_db, tmp_path, monkeypatch):
        """Retriable error on first attempt, success on second."""
        config = _minimal_config(test_db.name)
        monkeypatch.setenv("TEST_MONGO_URI", "mongodb://localhost:27017")
        handler = _make_handler([
            _error_response_body(500, "Server error"),  # attempt 1: retriable
            _ok_response_body(),                        # attempt 2: success
        ])
        _patch_provider(monkeypatch, config, handler)
        doc_ids = _insert_docs(test_db, "test_docs", [{"title": "Doc A"}])

        orch = Orchestrator(config, "# test", base_dir=tmp_path)
        try:
            run_result, _ = orch.run(run_number=1)
            assert run_result.success_count == 1
            assert run_result.error_count == 0
            # Two LLM calls made (1 retry + 1 success)
            assert len(handler.calls) == 2
            # MongoDB result shows retries
            doc = test_db["test_docs"].find_one({"_id": ObjectId(doc_ids[0])})
            result = doc["_analysis"]["test-analysis"]["run_1"]
            assert result["status"] == "success"
            assert result["retries"] == 1
        finally:
            orch.close()

    def test_non_retriable_error(self, test_db, tmp_path, monkeypatch):
        """context_length_exceeded is not retried."""
        config = _minimal_config(test_db.name)
        monkeypatch.setenv("TEST_MONGO_URI", "mongodb://localhost:27017")
        handler = _make_handler([
            _error_response_body(400, "maximum context length exceeded"),
        ])
        _patch_provider(monkeypatch, config, handler)
        doc_ids = _insert_docs(test_db, "test_docs", [{"title": "Doc A"}])

        orch = Orchestrator(config, "# test", base_dir=tmp_path)
        try:
            run_result, _ = orch.run(run_number=1)
            assert run_result.success_count == 0
            assert run_result.error_count == 1
            # Only 1 LLM call — no retries for context_length
            assert len(handler.calls) == 1
            # Error recorded in MongoDB
            doc = test_db["test_docs"].find_one({"_id": ObjectId(doc_ids[0])})
            result = doc["_analysis"]["test-analysis"]["run_1"]
            assert result["status"] == "error"
            assert result["error"]["type"] == "context_length_exceeded"
            assert result["error"]["retriable"] is False
            assert result["error"]["attempts"] == 1
        finally:
            orch.close()

    def test_all_retries_exhausted(self, test_db, tmp_path, monkeypatch):
        """All retry attempts fail — document recorded as error."""
        config_data = {
            "analysis_key": "test-analysis",
            "database": {
                "connection_env_var": "TEST_MONGO_URI",
                "name": test_db.name,
                "collection": "test_docs",
            },
            "fields": ["title"],
            "prompt": "Classify:\n{document}\n\nReturn JSON.",
            "llm": {"model_id": "test-model"},
            "api": {"provider": "openrouter", "api_key_env_var": "TEST_API_KEY"},
            "processing": {"max_retries": 2, "backoff_seconds": [0.01, 0.01]},
        }
        config = Config.model_validate(config_data)
        monkeypatch.setenv("TEST_MONGO_URI", "mongodb://localhost:27017")
        handler = _make_handler([
            _error_response_body(500, "Server error"),
            _error_response_body(500, "Server error"),
            _error_response_body(500, "Server error"),
        ])
        _patch_provider(monkeypatch, config, handler)
        _insert_docs(test_db, "test_docs", [{"title": "Doc A"}])

        orch = Orchestrator(config, "# test", base_dir=tmp_path)
        try:
            run_result, _ = orch.run(run_number=1)
            assert run_result.error_count == 1
            # max_retries=2 → 3 total attempts
            assert len(handler.calls) == 3
        finally:
            orch.close()

    def test_schema_validation_error_retried(self, test_db, tmp_path, monkeypatch):
        """SchemaValidationError is retriable."""
        config_data = {
            "analysis_key": "test-analysis",
            "database": {
                "connection_env_var": "TEST_MONGO_URI",
                "name": test_db.name,
                "collection": "test_docs",
            },
            "fields": ["title"],
            "prompt": "Classify:\n{document}\n\nReturn JSON matching: {schema}",
            "output_schema": {"doc_type": {"type": "string", "enum": ["law", "guidance"]}},
            "llm": {"model_id": "test-model"},
            "api": {"provider": "openrouter", "api_key_env_var": "TEST_API_KEY"},
            "processing": {"max_retries": 1, "backoff_seconds": [0.01]},
        }
        config = Config.model_validate(config_data)
        monkeypatch.setenv("TEST_MONGO_URI", "mongodb://localhost:27017")
        handler = _make_handler([
            # First: fails schema validation (invalid enum value)
            _ok_response_body('{"doc_type": "INVALID"}'),
            # Second: passes
            _ok_response_body('{"doc_type": "law"}'),
        ])
        _patch_provider(monkeypatch, config, handler)
        _insert_docs(test_db, "test_docs", [{"title": "Doc A"}])

        orch = Orchestrator(config, "# test", base_dir=tmp_path)
        try:
            run_result, _ = orch.run(run_number=1)
            assert run_result.success_count == 1
            assert len(handler.calls) == 2
        finally:
            orch.close()

    def test_malformed_json_retried(self, test_db, tmp_path, monkeypatch):
        """Malformed JSON response (ParseError) is retriable."""
        config = _minimal_config(test_db.name)
        config_data = {
            "analysis_key": "test-analysis",
            "database": {
                "connection_env_var": "TEST_MONGO_URI",
                "name": test_db.name,
                "collection": "test_docs",
            },
            "fields": ["title"],
            "prompt": "Classify:\n{document}\n\nReturn JSON.",
            "llm": {"model_id": "test-model"},
            "api": {"provider": "openrouter", "api_key_env_var": "TEST_API_KEY"},
            "processing": {"max_retries": 1, "backoff_seconds": [0.01]},
        }
        config = Config.model_validate(config_data)
        monkeypatch.setenv("TEST_MONGO_URI", "mongodb://localhost:27017")
        handler = _make_handler([
            _ok_response_body("not valid json {{{"),  # ParseError
            _ok_response_body('{"doc_type": "law"}'),  # success
        ])
        _patch_provider(monkeypatch, config, handler)
        _insert_docs(test_db, "test_docs", [{"title": "Doc A"}])

        orch = Orchestrator(config, "# test", base_dir=tmp_path)
        try:
            run_result, _ = orch.run(run_number=1)
            assert run_result.success_count == 1
            assert len(handler.calls) == 2
        finally:
            orch.close()

    def test_truncated_response_retried(self, test_db, tmp_path, monkeypatch):
        """finish_reason='length' (ParseError truncated_response) is retriable."""
        config_data = {
            "analysis_key": "test-analysis",
            "database": {
                "connection_env_var": "TEST_MONGO_URI",
                "name": test_db.name,
                "collection": "test_docs",
            },
            "fields": ["title"],
            "prompt": "Classify:\n{document}\n\nReturn JSON.",
            "llm": {"model_id": "test-model"},
            "api": {"provider": "openrouter", "api_key_env_var": "TEST_API_KEY"},
            "processing": {"max_retries": 1, "backoff_seconds": [0.01]},
        }
        config = Config.model_validate(config_data)
        monkeypatch.setenv("TEST_MONGO_URI", "mongodb://localhost:27017")
        # First response: truncated (finish_reason='length')
        truncated = (200, {
            "choices": [{"message": {"content": '{"partial": "da'}, "finish_reason": "length"}],
            "usage": {"prompt_tokens": 100, "completion_tokens": 50},
            "model": "test-model",
        })
        handler = _make_handler([
            truncated,
            _ok_response_body('{"doc_type": "law"}'),
        ])
        _patch_provider(monkeypatch, config, handler)
        _insert_docs(test_db, "test_docs", [{"title": "Doc A"}])

        orch = Orchestrator(config, "# test", base_dir=tmp_path)
        try:
            run_result, _ = orch.run(run_number=1)
            assert run_result.success_count == 1
            assert len(handler.calls) == 2
        finally:
            orch.close()
```

- [x] **7.2: Run tests to verify they pass**

Run: `pytest tests/test_orchestrator.py::TestRunErrorHandling -v`

Expected: All 6 tests PASS (the worker's retry logic was implemented in Task 6).

If any test fails, debug and fix. Possible issues:
- The `error_message` passed to `failure_detector.record()` might not match what the test expects — `failure_detector.record()` takes `error_type`, not `error_message`. Check the call site.
- Schema validation error might not reach the retry path if the code catches it differently.

- [x] **7.3: Commit**

```bash
git add tests/test_orchestrator.py
git commit -m "test(orchestrator): error handling — retries, non-retriable, parse, schema, truncated"
```
  ✓ Done — all 6 error handling tests passed immediately (worker retry logic already implemented in Task 6)

---

### Task 8: run() — fatal conditions + SIGINT

**Files:**
- Modify: `tests/test_orchestrator.py`
- Modify: `custom_analyser/orchestrator.py` (if fixes needed)

- [x] **8.1: Write tests for fatal conditions and SIGINT**

Add to `tests/test_orchestrator.py`:

```python
class TestRunFatalConditions:
    """FatalProviderError, failure detector, and SIGINT handling."""

    def test_fatal_provider_error_stops_run(self, test_db, tmp_path, monkeypatch):
        """HTTP 401 (FatalProviderError) stops processing immediately."""
        config = _minimal_config(test_db.name)
        monkeypatch.setenv("TEST_MONGO_URI", "mongodb://localhost:27017")
        handler = _make_handler([
            _error_response_body(401, "Unauthorized"),
        ])
        _patch_provider(monkeypatch, config, handler)
        _insert_docs(test_db, "test_docs", [
            {"title": "Doc A"},
            {"title": "Doc B"},
        ])

        orch = Orchestrator(config, "# test", base_dir=tmp_path)
        try:
            run_result, _ = orch.run(run_number=1)
            # Run completes but is interrupted
            audit = test_db["_analysis_runs"].find_one({
                "analysis_key": "test-analysis", "run_number": 1,
            })
            assert audit["status"] == "interrupted"
        finally:
            orch.close()

    def test_failure_detector_stops_dispatch(self, test_db, tmp_path, monkeypatch):
        """Consecutive same-type errors trigger fatal condition."""
        config_data = {
            "analysis_key": "test-analysis",
            "database": {
                "connection_env_var": "TEST_MONGO_URI",
                "name": test_db.name,
                "collection": "test_docs",
            },
            "fields": ["title"],
            "prompt": "Classify:\n{document}\n\nReturn JSON.",
            "llm": {"model_id": "test-model"},
            "api": {"provider": "openrouter", "api_key_env_var": "TEST_API_KEY"},
            "processing": {
                "max_concurrent": 1,
                "max_retries": 0,
                "consecutive_failure_limit": 3,
                "error_rate_window": 100,
                "error_rate_threshold": 0.99,
            },
        }
        config = Config.model_validate(config_data)
        monkeypatch.setenv("TEST_MONGO_URI", "mongodb://localhost:27017")
        handler = _make_handler([_error_response_body(500, "down")])
        _patch_provider(monkeypatch, config, handler)
        # Insert more docs than the consecutive limit
        _insert_docs(test_db, "test_docs", [
            {"title": f"Doc {i}"} for i in range(10)
        ])

        orch = Orchestrator(config, "# test", base_dir=tmp_path)
        try:
            run_result, _ = orch.run(run_number=1)
            # Failure detector triggered — not all 10 docs processed
            total = run_result.success_count + run_result.error_count
            assert total < 10
            assert run_result.error_count >= 3
            audit = test_db["_analysis_runs"].find_one({
                "analysis_key": "test-analysis", "run_number": 1,
            })
            assert audit["status"] == "interrupted"
        finally:
            orch.close()

    def test_sigint_sets_shutdown_flag(self, test_db, tmp_path, monkeypatch):
        """First Ctrl+C stops dispatch, lets in-flight finish."""
        config_data = {
            "analysis_key": "test-analysis",
            "database": {
                "connection_env_var": "TEST_MONGO_URI",
                "name": test_db.name,
                "collection": "test_docs",
            },
            "fields": ["title"],
            "prompt": "Classify:\n{document}\n\nReturn JSON.",
            "llm": {"model_id": "test-model"},
            "api": {"provider": "openrouter", "api_key_env_var": "TEST_API_KEY"},
            "processing": {"max_concurrent": 1},
        }
        config = Config.model_validate(config_data)
        monkeypatch.setenv("TEST_MONGO_URI", "mongodb://localhost:27017")

        call_count = [0]

        def slow_handler(request):
            call_count[0] += 1
            if call_count[0] == 2:
                # Simulate Ctrl+C during second document
                os.kill(os.getpid(), signal.SIGINT)
            _, body = _ok_response_body()
            return httpx.Response(200, json=body)

        _patch_provider(monkeypatch, config, httpx.MockTransport(slow_handler))
        _insert_docs(test_db, "test_docs", [
            {"title": f"Doc {i}"} for i in range(5)
        ])

        orch = Orchestrator(config, "# test", base_dir=tmp_path)
        try:
            run_result, _ = orch.run(run_number=1)
            # Not all 5 docs processed — shutdown stopped dispatch
            total = run_result.success_count + run_result.error_count
            assert total < 5
            assert run_result.success_count >= 1
            audit = test_db["_analysis_runs"].find_one({
                "analysis_key": "test-analysis", "run_number": 1,
            })
            assert audit["status"] == "interrupted"
        finally:
            orch.close()
```

Note: Also add `import signal` and `import os` to the test file imports if not already present.

- [x] **8.2: Run tests to verify they pass**

Run: `pytest tests/test_orchestrator.py::TestRunFatalConditions -v`

Expected: All 3 tests PASS (fatal handling, failure detection, and SIGINT are implemented in Task 6's run()).

If any test fails, debug. Common issues:
- The `failure_detector.record()` call might be passing `event.error_message` instead of the `error_type`. The FailureDetector expects `error_type` (e.g., "api_error"), not the full message string. Fix: the worker needs to pass the error_type to the ProgressEvent (or the main thread needs access to it). **If this happens**, update the `ProgressEvent` dataclass to include `error_type: str | None` or have the main thread extract error_type from the disk file. See the deviation note below.
- The SIGINT test timing might be flaky. The `os.kill(os.getpid(), signal.SIGINT)` sends the signal synchronously, but the handler might not fire during the MockTransport handler if the GIL isn't released. If the test is flaky, add a small `time.sleep(0.01)` after the `os.kill`.

**Likely deviation — failure_detector.record() needs error_type, not error_message:**

The `failure_detector.record(status, error_type)` expects `error_type` (e.g., `"api_error"`, `"timeout"`), but the current `ProgressEvent` only has `error_message` (the human-readable string). The main thread calls `failure_detector.record(event.status, event.error_message)` which passes the wrong value.

Fix: Either add an `error_type` field to `ProgressEvent`, or have the main loop track error_type separately. The simplest fix is to add `error_type: str | None` to `ProgressEvent`:

In `orchestrator.py`, update the `ProgressEvent` dataclass:

```python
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
```

Update the worker's return statement to include `error_type`:
```python
            return ProgressEvent(
                doc_id=doc.doc_id,
                status=status,
                duration_ms=duration_ms,
                error_message=error_message,
                error_type=error_type,
                tokens=tokens,
                sequence_number=0,
            )
```

Update the `failure_detector.record()` call in the main loop:
```python
                        condition = failure_detector.record(
                            event.status, event.error_type,
                        )
```

Update all existing test assertions that construct `ProgressEvent` to include `error_type=None`.

- [x] **8.3: Commit**

```bash
git add custom_analyser/orchestrator.py tests/test_orchestrator.py
git commit -m "test(orchestrator): fatal provider error, failure detector, SIGINT handling"
```
  ⚠️ Deviation — 3 fixes required:
  1. **ProgressEvent.error_type** (plan-anticipated): Added `error_type: str | None` field to ProgressEvent dataclass. `failure_detector.record(status, error_type)` expects error_type string (e.g. "api_error"), not the human-readable `error_message`. Updated worker return and failure_detector.record() call accordingly.
  2. **MockTransport double-wrapping**: Plan's SIGINT test passed `httpx.MockTransport(slow_handler)` to `_patch_provider`, but `_patch_provider` already wraps handler in MockTransport. Fix: pass raw `slow_handler` directly.
  3. **SIGINT run_status**: SIGINT handler set `shutdown_event` but `run_status` remained "completed". Added check in finally block: `if shutdown_event.is_set() and run_status == "completed": run_status = "interrupted"`.

---

### Task 9: run() — overwrite, version cap, aggregation

**Files:**
- Modify: `tests/test_orchestrator.py`
- Modify: `custom_analyser/orchestrator.py` (if fixes needed)

- [x] **9.1: Write tests for overwrite, version cap, and aggregation**

Add to `tests/test_orchestrator.py`:

```python
class TestRunOperational:
    """Overwrite archive, version cap, aggregation output."""

    def test_overwrite_archives_old_directory(self, test_db, tmp_path, monkeypatch):
        config = _minimal_config(test_db.name)
        monkeypatch.setenv("TEST_MONGO_URI", "mongodb://localhost:27017")
        handler = _make_handler([_ok_response_body()])
        _patch_provider(monkeypatch, config, handler)
        _insert_docs(test_db, "test_docs", [{"title": "Doc A"}])

        # Create an existing run directory
        old_dir = tmp_path / "output" / "test-analysis" / "run_1"
        old_dir.mkdir(parents=True)
        (old_dir / "old_file.txt").write_text("old content")

        orch = Orchestrator(config, "# test", base_dir=tmp_path)
        try:
            orch.run(run_number=1, overwrite=True)
            # Old directory archived
            analysis_dir = tmp_path / "output" / "test-analysis"
            archived = [
                d.name for d in analysis_dir.iterdir()
                if d.name.startswith("run_1_archived_")
            ]
            assert len(archived) == 1
            # New run directory exists
            assert (analysis_dir / "run_1").exists()
            assert (analysis_dir / "run_1" / "config.yaml").exists()
        finally:
            orch.close()

    def test_version_cap_unsets_old_runs(self, test_db, tmp_path, monkeypatch):
        """Run 4 should unset run_1 (cap 3: keep 2, 3, 4)."""
        config = _minimal_config(test_db.name)
        monkeypatch.setenv("TEST_MONGO_URI", "mongodb://localhost:27017")
        handler = _make_handler([_ok_response_body()])
        _patch_provider(monkeypatch, config, handler)
        doc_ids = _insert_docs(test_db, "test_docs", [{"title": "Doc A"}])

        # Simulate existing run_1, run_2, run_3 results
        test_db["test_docs"].update_one(
            {"_id": ObjectId(doc_ids[0])},
            {"$set": {
                "_analysis.test-analysis.run_1": {"status": "success"},
                "_analysis.test-analysis.run_2": {"status": "success"},
                "_analysis.test-analysis.run_3": {"status": "success"},
            }},
        )

        orch = Orchestrator(config, "# test", base_dir=tmp_path)
        try:
            orch.run(run_number=4)
            doc = test_db["test_docs"].find_one({"_id": ObjectId(doc_ids[0])})
            analysis = doc["_analysis"]["test-analysis"]
            # run_1 should be unset
            assert "run_1" not in analysis
            # run_2, run_3, run_4 should exist
            assert "run_2" in analysis
            assert "run_3" in analysis
            assert "run_4" in analysis
        finally:
            orch.close()

    def test_version_cap_no_unset_for_early_runs(self, test_db, tmp_path, monkeypatch):
        """Runs 1-3 don't unset anything (cap 3)."""
        config = _minimal_config(test_db.name)
        monkeypatch.setenv("TEST_MONGO_URI", "mongodb://localhost:27017")
        handler = _make_handler([_ok_response_body()])
        _patch_provider(monkeypatch, config, handler)
        doc_ids = _insert_docs(test_db, "test_docs", [{"title": "Doc A"}])
        test_db["test_docs"].update_one(
            {"_id": ObjectId(doc_ids[0])},
            {"$set": {
                "_analysis.test-analysis.run_1": {"status": "success"},
                "_analysis.test-analysis.run_2": {"status": "success"},
            }},
        )

        orch = Orchestrator(config, "# test", base_dir=tmp_path)
        try:
            orch.run(run_number=3)
            doc = test_db["test_docs"].find_one({"_id": ObjectId(doc_ids[0])})
            analysis = doc["_analysis"]["test-analysis"]
            # All three runs should exist
            assert "run_1" in analysis
            assert "run_2" in analysis
            assert "run_3" in analysis
        finally:
            orch.close()

    def test_aggregation_written(self, test_db, tmp_path, monkeypatch):
        config = _minimal_config(test_db.name)
        monkeypatch.setenv("TEST_MONGO_URI", "mongodb://localhost:27017")
        handler = _make_handler([
            _ok_response_body('{"doc_type": "law", "confidence": 0.9}'),
            _ok_response_body('{"doc_type": "guidance", "confidence": 0.8}'),
        ])
        _patch_provider(monkeypatch, config, handler)
        _insert_docs(test_db, "test_docs", [
            {"title": "Doc A"},
            {"title": "Doc B"},
        ])

        orch = Orchestrator(config, "# test", base_dir=tmp_path)
        try:
            run_result, agg = orch.run(run_number=1)

            # Aggregation returned
            assert agg is not None
            assert agg["run_number"] == 1
            assert agg["success_count"] == 2
            assert "doc_type" in agg["field_discovery"]

            # Aggregation written to disk
            agg_file = tmp_path / "output" / "test-analysis" / "run_1" / "aggregation.json"
            assert agg_file.exists()
            disk_agg = json.loads(agg_file.read_text())
            assert disk_agg["success_count"] == 2
        finally:
            orch.close()

    def test_no_aggregation_when_all_errors(self, test_db, tmp_path, monkeypatch):
        """When all documents fail, aggregation is None."""
        config_data = {
            "analysis_key": "test-analysis",
            "database": {
                "connection_env_var": "TEST_MONGO_URI",
                "name": test_db.name,
                "collection": "test_docs",
            },
            "fields": ["title"],
            "prompt": "Classify:\n{document}\n\nReturn JSON.",
            "llm": {"model_id": "test-model"},
            "api": {"provider": "openrouter", "api_key_env_var": "TEST_API_KEY"},
            "processing": {"max_retries": 0},
        }
        config = Config.model_validate(config_data)
        monkeypatch.setenv("TEST_MONGO_URI", "mongodb://localhost:27017")
        handler = _make_handler([_error_response_body(500, "down")])
        _patch_provider(monkeypatch, config, handler)
        _insert_docs(test_db, "test_docs", [{"title": "Doc A"}])

        orch = Orchestrator(config, "# test", base_dir=tmp_path)
        try:
            run_result, agg = orch.run(run_number=1)
            assert agg is None
            agg_file = tmp_path / "output" / "test-analysis" / "run_1" / "aggregation.json"
            assert not agg_file.exists()
        finally:
            orch.close()

    def test_audit_record_with_resume(self, test_db, tmp_path, monkeypatch):
        """Resumed run includes original_config_snapshot in audit."""
        config = _minimal_config(test_db.name)
        monkeypatch.setenv("TEST_MONGO_URI", "mongodb://localhost:27017")
        handler = _make_handler([_ok_response_body()])
        _patch_provider(monkeypatch, config, handler)
        _insert_docs(test_db, "test_docs", [{"title": "Doc A"}])

        # Insert original run's audit record
        test_db["_analysis_runs"].insert_one({
            "analysis_key": "test-analysis",
            "run_number": 1,
            "config_snapshot": {"prompt": "original prompt"},
        })

        orch = Orchestrator(config, "# test", base_dir=tmp_path)
        try:
            orch.run(run_number=1, resumed_from_run_number=1)
            # Find the NEW audit record (there are now 2 for run_number=1)
            records = list(test_db["_analysis_runs"].find({
                "analysis_key": "test-analysis",
                "run_number": 1,
                "status": "completed",
            }))
            assert len(records) == 1
            assert records[0]["original_config_snapshot"] == {"prompt": "original prompt"}
            assert records[0]["resumed_from_run_number"] == 1
        finally:
            orch.close()

    def test_run_log_created(self, test_db, tmp_path, monkeypatch):
        config = _minimal_config(test_db.name)
        monkeypatch.setenv("TEST_MONGO_URI", "mongodb://localhost:27017")
        handler = _make_handler([_ok_response_body()])
        _patch_provider(monkeypatch, config, handler)
        _insert_docs(test_db, "test_docs", [{"title": "Doc A"}])

        orch = Orchestrator(config, "# test", base_dir=tmp_path)
        try:
            orch.run(run_number=1)
            log_file = tmp_path / "output" / "test-analysis" / "run_1" / "run.log"
            assert log_file.exists()
            log_content = log_file.read_text()
            # At least one log line from the worker
            assert len(log_content) > 0
        finally:
            orch.close()
```

- [x] **9.2: Run tests to verify they pass**

Run: `pytest tests/test_orchestrator.py::TestRunOperational -v`

Expected: All 7 tests PASS (the implementation is already in place from Task 6).

If any test fails, debug and fix. Possible issues:
- The `_patch_provider` function creates a new provider for each test, but the SIGINT test uses `httpx.MockTransport(slow_handler)` directly — make sure the test's direct `_patch_provider` call signature matches.
- The version cap `runs_to_unset` list might be passed as empty list `[]` instead of `None` to `write_result`. The DocumentClient skips `$unset` when the list is falsy, so `[]` should be fine. But verify.

- [x] **9.3: Run full test suite**

Run: `pytest -v`

Expected: All tests pass (179 existing + new orchestrator tests).

- [x] **9.4: Commit**

```bash
git add tests/test_orchestrator.py
git commit -m "test(orchestrator): overwrite archive, version cap, aggregation, audit, logging"
```
  ⚠️ Deviation — `audit_client.py` modified: `update_run_record` now filters on `status: "running"` in addition to `analysis_key` + `run_number`. Without this, the resume test (which creates two records with the same analysis_key/run_number) hit the wrong record via `update_one`. Also staged `custom_analyser/audit_client.py` in addition to the plan's file list. All 220 tests pass including existing audit_client tests.

---

## Implementation Notes

**Imports cleanup:** After all tasks are complete, verify `custom_analyser/orchestrator.py` has no duplicate imports. The file imports from many modules — keep them organized:

```
# Standard library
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

# Third-party
import pymongo
import tiktoken
from rich.logging import RichHandler

# Internal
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
```

**Known issue — ProgressEvent.error_type:** The `data.md` Section 4.6 doesn't list `error_type` as a ProgressEvent field. We added it because `failure_detector.record()` needs the error type (not the human-readable message). This is a minor contract extension — the CLI can ignore the field. Record as a deviation.

**Test count estimate:** ~35 new tests across 8 test classes (6 data contracts + 2 constructor + 8 preflight + 5 wrappers + 4 happy path + 6 error handling + 3 fatal conditions + 7 operational = 41 tests). Exact count may vary slightly depending on test discovery.
