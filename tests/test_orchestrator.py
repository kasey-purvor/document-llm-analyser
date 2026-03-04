"""Tests for orchestrator — pipeline coordination."""

import json
import os
import time
from pathlib import Path
from unittest.mock import MagicMock

from bson import ObjectId
import httpx
import pytest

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
            sample_documents=[{"title": "Test"}],
            sample_prompt="Classify this",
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
            error_type=None,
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
            status="completed",
        )
        assert rr.success_count == 89
        assert rr.total_tokens["output"] == 18500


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

    def test_preflight_includes_samples(self, test_db, monkeypatch):
        """preflight() populates sample_documents (up to 3) and sample_prompt."""
        config = _minimal_config(test_db.name)
        monkeypatch.setenv("TEST_MONGO_URI", "mongodb://localhost:27017")
        _insert_docs(test_db, "test_docs", [
            {"title": "Doc A"},
            {"title": "Doc B"},
            {"title": "Doc C"},
            {"title": "Doc D"},
        ])

        orch = Orchestrator(config, "# test config")
        try:
            preflight = orch.preflight()
            # sample_documents: list of dicts with extracted fields
            assert isinstance(preflight.sample_documents, list)
            assert 1 <= len(preflight.sample_documents) <= 3
            for sample in preflight.sample_documents:
                assert isinstance(sample, dict)
                assert "title" in sample

            # sample_prompt: one fully rendered prompt
            assert isinstance(preflight.sample_prompt, str)
            assert len(preflight.sample_prompt) > 0
        finally:
            orch.close()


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

    def test_run_result_has_status_completed(self, test_db, tmp_path, monkeypatch):
        """run() returns RunResult with status='completed' on normal finish."""
        config = _minimal_config(test_db.name)
        monkeypatch.setenv("TEST_MONGO_URI", "mongodb://localhost:27017")
        handler = _make_handler([_ok_response_body()])
        _patch_provider(monkeypatch, config, handler)
        _insert_docs(test_db, "test_docs", [{"title": "Doc A"}])

        orch = Orchestrator(config, "# test", base_dir=tmp_path)
        try:
            run_result, _ = orch.run(1)
            assert run_result.status == "completed"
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
        import signal as signal_mod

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
                os.kill(os.getpid(), signal_mod.SIGINT)
            _, body = _ok_response_body()
            return httpx.Response(200, json=body)

        _patch_provider(monkeypatch, config, slow_handler)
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
