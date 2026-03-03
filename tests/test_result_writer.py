"""Tests for the ResultWriter component."""

from pathlib import Path

from custom_analyser.result_writer import ResultWriter


class TestSetupRunDirectory:
    """Directory creation and config snapshot."""

    def test_creates_directory_tree_and_config(self, tmp_path):
        writer = ResultWriter("classification_v1", run_number=1, base_dir=tmp_path)
        config_yaml = "analysis_key: classification_v1\nprompt: Classify this.\n"

        run_dir = writer.setup_run_directory(config_yaml)

        expected = tmp_path / "output" / "classification_v1" / "run_1"
        assert run_dir == expected
        assert (expected / "results").is_dir()
        config_path = expected / "config.yaml"
        assert config_path.read_text() == config_yaml

    def test_run_directory_path_format(self, tmp_path):
        writer = ResultWriter("cross_refs", run_number=3, base_dir=tmp_path)
        run_dir = writer.setup_run_directory("key: cross_refs\n")
        assert run_dir == tmp_path / "output" / "cross_refs" / "run_3"
        assert run_dir.is_dir()


import json


class TestWriteResult:
    """Atomic per-document result writes."""

    def test_writes_result_as_json(self, tmp_path):
        writer = ResultWriter("test_key", run_number=1, base_dir=tmp_path)
        writer.setup_run_directory("config: test\n")

        result = {
            "doc_id": "507f1f77bcf86cd799439011",
            "status": "success",
            "result": {"doc_type": "regulation"},
            "error": None,
            "processed_at": "2026-02-24T14:32:01Z",
            "config_hash": "abc123",
            "model": "test-model",
            "tokens": {"input": 100, "output": 50},
            "duration_ms": 500,
            "retries": 0,
            "source_fields": {"title": "Test Doc"},
            "full_prompt": "Classify this document.",
        }
        writer.write_result("507f1f77bcf86cd799439011", result)

        result_path = tmp_path / "output" / "test_key" / "run_1" / "results" / "507f1f77bcf86cd799439011.json"
        assert result_path.exists()
        loaded = json.loads(result_path.read_text())
        assert loaded == result

    def test_no_tmp_file_remains(self, tmp_path):
        writer = ResultWriter("test_key", run_number=1, base_dir=tmp_path)
        writer.setup_run_directory("config: test\n")

        writer.write_result("abc123", {"status": "success"})

        results_dir = tmp_path / "output" / "test_key" / "run_1" / "results"
        tmp_files = list(results_dir.glob("*.tmp"))
        assert tmp_files == []

    def test_writes_error_result(self, tmp_path):
        writer = ResultWriter("test_key", run_number=1, base_dir=tmp_path)
        writer.setup_run_directory("config: test\n")

        result = {
            "doc_id": "err_doc_001",
            "status": "error",
            "result": None,
            "error": {"type": "timeout", "message": "Request timed out", "retriable": True, "attempts": 4},
        }
        writer.write_result("err_doc_001", result)

        result_path = tmp_path / "output" / "test_key" / "run_1" / "results" / "err_doc_001.json"
        loaded = json.loads(result_path.read_text())
        assert loaded["status"] == "error"
        assert loaded["error"]["type"] == "timeout"


class TestWriteAggregation:
    """Post-processing aggregation output."""

    def test_writes_aggregation_json(self, tmp_path):
        writer = ResultWriter("test_key", run_number=1, base_dir=tmp_path)
        writer.setup_run_directory("config: test\n")

        aggregation = {
            "run_number": 1,
            "document_count": 90,
            "success_count": 89,
            "error_count": 1,
            "field_discovery": {"doc_type": {"count": 89, "percentage": 100.0}},
            "value_counts": {"doc_type": {"regulation": 45, "statute": 25}},
            "numeric_stats": {"confidence": {"min": 0.65, "max": 0.98, "mean": 0.87}},
            "custom": None,
        }
        writer.write_aggregation(aggregation)

        agg_path = tmp_path / "output" / "test_key" / "run_1" / "aggregation.json"
        assert agg_path.exists()
        loaded = json.loads(agg_path.read_text())
        assert loaded == aggregation
