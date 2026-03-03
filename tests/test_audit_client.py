"""Tests for AuditClient — _analysis_runs collection interactions."""

import pytest

from custom_analyser.audit_client import AuditClient


def _make_run_record(**overrides):
    """Minimal audit log record (data.md Section 5)."""
    base = {
        "analysis_key": "classification",
        "run_number": 1,
        "config_hash": "abc123",
        "config_snapshot": {"analysis_key": "classification", "prompt": "test"},
        "status": "running",
        "started_at": "2026-03-01T12:00:00Z",
        "completed_at": None,
        "cli_flags": {"resume": False, "overwrite": False, "dry_run": False, "run": None},
        "counts": {"total": 0, "success": 0, "error": 0, "skipped": 0},
        "tokens": {"input": 0, "output": 0},
        "estimated_cost": 0.0,
        "duration_seconds": 0.0,
        "resumed_from_run_number": None,
        "original_config_snapshot": None,
    }
    base.update(overrides)
    return base


class TestEnsureIndex:

    def test_creates_index(self, test_db):
        client = AuditClient(test_db)
        client.ensure_index()

        indexes = test_db["_analysis_runs"].index_information()
        # Find the compound index (not the default _id index)
        compound = [
            v for v in indexes.values()
            if v["key"] == [("analysis_key", 1), ("run_number", -1)]
        ]
        assert len(compound) == 1

    def test_idempotent(self, test_db):
        client = AuditClient(test_db)
        client.ensure_index()
        client.ensure_index()  # should not raise

        indexes = test_db["_analysis_runs"].index_information()
        compound = [
            v for v in indexes.values()
            if v["key"] == [("analysis_key", 1), ("run_number", -1)]
        ]
        assert len(compound) == 1


class TestCreateRunRecord:

    def test_inserts_record(self, test_db):
        client = AuditClient(test_db)
        record = _make_run_record()
        client.create_run_record(record)

        doc = test_db["_analysis_runs"].find_one({"analysis_key": "classification"})
        assert doc is not None
        assert doc["run_number"] == 1
        assert doc["status"] == "running"
        assert doc["config_snapshot"]["prompt"] == "test"


class TestUpdateRunRecord:

    def test_updates_fields(self, test_db):
        client = AuditClient(test_db)
        client.create_run_record(_make_run_record())

        client.update_run_record("classification", 1, {
            "status": "completed",
            "completed_at": "2026-03-01T12:05:00Z",
            "counts": {"total": 100, "success": 95, "error": 5, "skipped": 0},
            "tokens": {"input": 150000, "output": 20000},
            "estimated_cost": 0.45,
            "duration_seconds": 300.0,
        })

        doc = test_db["_analysis_runs"].find_one({"analysis_key": "classification"})
        assert doc["status"] == "completed"
        assert doc["completed_at"] == "2026-03-01T12:05:00Z"
        assert doc["counts"]["success"] == 95
        assert doc["duration_seconds"] == 300.0


class TestGetConfigSnapshot:

    def test_returns_snapshot(self, test_db):
        client = AuditClient(test_db)
        client.create_run_record(_make_run_record(
            config_snapshot={"analysis_key": "classification", "prompt": "full config here"},
        ))

        snapshot = client.get_config_snapshot("classification", 1)
        assert snapshot is not None
        assert snapshot["prompt"] == "full config here"

    def test_returns_none_for_missing(self, test_db):
        client = AuditClient(test_db)
        assert client.get_config_snapshot("nonexistent", 1) is None


class TestGetRunMetadata:

    def test_returns_metadata(self, test_db):
        client = AuditClient(test_db)
        client.create_run_record(_make_run_record(
            status="completed",
            counts={"total": 100, "success": 95, "error": 5, "skipped": 0},
        ))

        meta = client.get_run_metadata("classification", 1)
        assert meta is not None
        assert meta["run_number"] == 1
        assert meta["status"] == "completed"
        assert meta["counts"]["total"] == 100
        assert "started_at" in meta

    def test_returns_none_for_missing(self, test_db):
        client = AuditClient(test_db)
        assert client.get_run_metadata("nonexistent", 1) is None
