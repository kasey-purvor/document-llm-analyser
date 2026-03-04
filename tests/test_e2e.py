"""End-to-end tests — real OpenAI API + real MongoDB.

Run with: pytest -m e2e -o "addopts="
Requires: OPENAI_API_KEY env var, local MongoDB on port 27017.
"""

import json
import os

import pytest
import yaml
from bson import ObjectId

from custom_analyser.cli import main

# Module-level markers: apply to all tests in this file.
# - e2e: enables explicit selection with `pytest -m e2e`
# - skipif: skips when OPENAI_API_KEY is not available
pytestmark = [
    pytest.mark.e2e,
    pytest.mark.skipif(
        not os.environ.get("OPENAI_API_KEY"),
        reason="OPENAI_API_KEY not set",
    ),
]


# ---------------------------------------------------------------------------
# Shared test data and helpers
# ---------------------------------------------------------------------------

def _test_docs():
    """Return fresh test documents (avoids _id mutation between tests)."""
    return [
        {
            "title": "Environmental Protection Act 1990",
            "category": "legislation",
            "content": "An act to define waste management and pollution control duties.",
        },
        {
            "title": "REST API Design Guidelines v2",
            "category": "technical",
            "content": "Best practices for versioning, pagination, and error responses.",
        },
        {
            "title": "Q1 Planning Meeting Notes",
            "category": "general",
            "content": "Discussed product roadmap priorities and hiring timeline.",
        },
    ]


def _base_config(db_name, collection_name, analysis_key):
    """Build a minimal E2E config dict.

    Uses TEST_MONGO_URI env var for MongoDB and OPENAI_API_KEY for the API.
    Processing tuned for fast, cheap test runs.
    """
    return {
        "analysis_key": analysis_key,
        "database": {
            "connection_env_var": "TEST_MONGO_URI",
            "name": db_name,
            "collection": collection_name,
        },
        "fields": ["title", "category", "content"],
        "field_format": "key_value",
        "prompt": (
            "Classify the following document.\n\n"
            "{document}\n\n"
            "Respond with JSON matching this schema:\n{schema}"
        ),
        "output_schema": {
            "doc_type": {
                "type": "string",
                "enum": ["legal", "technical", "general"],
            },
            "confidence": {"type": "number"},
        },
        "llm": {"model_id": "gpt-4o-mini"},
        "api": {
            "provider": "openai",
            "api_key_env_var": "OPENAI_API_KEY",
        },
        "processing": {
            "max_concurrent": 2,
            "max_retries": 1,
        },
    }


def _write_config(config_dict, tmp_path):
    """Write config dict as YAML to tmp_path/config.yaml, return path."""
    config_path = tmp_path / "config.yaml"
    with open(config_path, "w") as f:
        yaml.dump(config_dict, f)
    return config_path


# ---------------------------------------------------------------------------
# Scenario 1: Happy path (full run)
# ---------------------------------------------------------------------------

def test_happy_path(test_db, tmp_path, monkeypatch):
    """Full run: 3 documents classified, results verified in MongoDB + disk."""
    # --- Setup ---
    monkeypatch.setenv("TEST_MONGO_URI", "mongodb://localhost:27017")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("builtins.input", lambda _: "y")

    analysis_key = "e2e-happy"
    collection_name = "docs"
    docs = _test_docs()
    insert_result = test_db[collection_name].insert_many(docs)
    doc_ids = [str(oid) for oid in insert_result.inserted_ids]

    config = _base_config(test_db.name, collection_name, analysis_key)
    config_path = _write_config(config, tmp_path)

    # --- Run ---
    main(["--config", str(config_path)])

    # --- Verify MongoDB ---
    for doc_id in doc_ids:
        doc = test_db[collection_name].find_one({"_id": ObjectId(doc_id)})
        run_data = doc["_analysis"][analysis_key]["run_1"]
        assert run_data["status"] == "success"
        assert run_data["result"]["doc_type"] in ("legal", "technical", "general")
        assert isinstance(run_data["result"]["confidence"], (int, float))
        assert run_data["config_hash"]
        assert run_data["tokens"]["input"] > 0
        assert run_data["tokens"]["output"] > 0

    # --- Verify disk structure ---
    run_dir = tmp_path / "output" / analysis_key / "run_1"
    assert (run_dir / "config.yaml").exists()
    assert (run_dir / "run.log").exists()
    result_files = list((run_dir / "results").glob("*.json"))
    assert len(result_files) == 3

    # --- Verify per-document JSON files ---
    for result_file in result_files:
        data = json.loads(result_file.read_text())
        assert data["status"] == "success"
        assert data["source_fields"] is not None
        assert data["full_prompt"] is not None
        assert data["result"]["doc_type"] in ("legal", "technical", "general")
        assert isinstance(data["result"]["confidence"], (int, float))

    # --- Verify aggregation ---
    agg = json.loads((run_dir / "aggregation.json").read_text())
    assert agg["success_count"] == 3
    assert agg["error_count"] == 0
    assert "doc_type" in agg["field_discovery"]
    assert "confidence" in agg["field_discovery"]
    assert "doc_type" in agg["value_counts"]
    # All doc_type values must be from the enum
    for val in agg["value_counts"]["doc_type"]:
        assert val in ("legal", "technical", "general")


# ---------------------------------------------------------------------------
# Scenario 2: Dry run
# ---------------------------------------------------------------------------

def test_dry_run(test_db, tmp_path, monkeypatch):
    """Dry run: previews analysis without LLM calls, writes, or side effects."""
    # --- Setup ---
    monkeypatch.setenv("TEST_MONGO_URI", "mongodb://localhost:27017")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("builtins.input", lambda _: "y")

    analysis_key = "e2e-dryrun"
    collection_name = "docs"
    test_db[collection_name].insert_many(_test_docs())

    config = _base_config(test_db.name, collection_name, analysis_key)
    config_path = _write_config(config, tmp_path)

    # --- Run with --dry-run ---
    main(["--config", str(config_path), "--dry-run"])

    # --- Verify no MongoDB writes ---
    for doc in test_db[collection_name].find():
        assert "_analysis" not in doc

    # --- Verify no disk output ---
    assert not (tmp_path / "output").exists()


# ---------------------------------------------------------------------------
# Scenario 3: Resume
# ---------------------------------------------------------------------------

def test_resume(test_db, tmp_path, monkeypatch):
    """Resume: skips already-successful docs, processes only new ones."""
    # --- Setup ---
    monkeypatch.setenv("TEST_MONGO_URI", "mongodb://localhost:27017")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("builtins.input", lambda _: "y")

    analysis_key = "e2e-resume"
    collection_name = "docs"

    # --- Phase 1: Initial run with 3 docs ---
    docs = _test_docs()
    insert_result = test_db[collection_name].insert_many(docs)
    phase1_ids = [str(oid) for oid in insert_result.inserted_ids]

    config = _base_config(test_db.name, collection_name, analysis_key)
    config_path = _write_config(config, tmp_path)

    main(["--config", str(config_path)])

    # Capture phase 1 timestamps for later comparison
    phase1_timestamps = {}
    for doc_id in phase1_ids:
        doc = test_db[collection_name].find_one({"_id": ObjectId(doc_id)})
        phase1_timestamps[doc_id] = doc["_analysis"][analysis_key]["run_1"]["processed_at"]

    # --- Phase 2: Insert 2 more docs, resume ---
    new_docs = [
        {
            "title": "Health and Safety Executive Report",
            "category": "legislation",
            "content": "Annual report on workplace safety compliance metrics.",
        },
        {
            "title": "Database Migration Playbook",
            "category": "technical",
            "content": "Step-by-step guide for PostgreSQL to MongoDB migration.",
        },
    ]
    insert_result2 = test_db[collection_name].insert_many(new_docs)
    phase2_ids = [str(oid) for oid in insert_result2.inserted_ids]

    main(["--config", str(config_path), "--resume"])

    # --- Verify: original 3 docs unchanged ---
    for doc_id in phase1_ids:
        doc = test_db[collection_name].find_one({"_id": ObjectId(doc_id)})
        run_data = doc["_analysis"][analysis_key]["run_1"]
        assert run_data["processed_at"] == phase1_timestamps[doc_id]

    # --- Verify: new 2 docs have results ---
    for doc_id in phase2_ids:
        doc = test_db[collection_name].find_one({"_id": ObjectId(doc_id)})
        run_data = doc["_analysis"][analysis_key]["run_1"]
        assert run_data["status"] == "success"
        assert "doc_type" in run_data["result"]

    # --- Verify disk: 5 JSON files total (3 from phase 1 + 2 from phase 2) ---
    run_dir = tmp_path / "output" / analysis_key / "run_1"
    result_files = list((run_dir / "results").glob("*.json"))
    assert len(result_files) == 5

    # --- Verify aggregation ---
    # Note: aggregation covers only newly-processed docs (2), not all 5.
    # Full re-aggregation was deferred in chunk 6 post-review.
    agg = json.loads((run_dir / "aggregation.json").read_text())
    assert agg["success_count"] == 2
    assert agg["error_count"] == 0
    assert agg["document_count"] == 5


# ---------------------------------------------------------------------------
# Scenario 4: Context length exceeded
# ---------------------------------------------------------------------------

def test_context_length_exceeded(test_db, tmp_path, monkeypatch):
    """Oversized document gets non-retriable error, others succeed normally."""
    # --- Setup ---
    monkeypatch.setenv("TEST_MONGO_URI", "mongodb://localhost:27017")
    monkeypatch.chdir(tmp_path)
    monkeypatch.setattr("builtins.input", lambda _: "y")

    analysis_key = "e2e-context"
    collection_name = "docs"

    # 3 normal docs + 1 oversized (~1M chars, well beyond 128k context window)
    docs = _test_docs()
    docs.append({
        "title": "Oversized Document",
        "category": "test",
        "content": "x " * 500_000,
    })
    insert_result = test_db[collection_name].insert_many(docs)
    doc_ids = [str(oid) for oid in insert_result.inserted_ids]
    oversized_id = doc_ids[-1]
    normal_ids = doc_ids[:-1]

    config = _base_config(test_db.name, collection_name, analysis_key)
    config_path = _write_config(config, tmp_path)

    # --- Run ---
    main(["--config", str(config_path)])

    # --- Verify: normal docs succeeded ---
    for doc_id in normal_ids:
        doc = test_db[collection_name].find_one({"_id": ObjectId(doc_id)})
        run_data = doc["_analysis"][analysis_key]["run_1"]
        assert run_data["status"] == "success"
        assert "doc_type" in run_data["result"]

    # --- Verify: oversized doc failed with context_length_exceeded ---
    oversized_doc = test_db[collection_name].find_one(
        {"_id": ObjectId(oversized_id)}
    )
    run_data = oversized_doc["_analysis"][analysis_key]["run_1"]
    assert run_data["status"] == "error"
    assert run_data["error"]["type"] == "context_length_exceeded"
    assert run_data["error"]["retriable"] is False
    assert run_data["error"]["attempts"] == 1  # No retries wasted

    # --- Verify: run completed normally (not fatal) ---
    # All 4 docs have results (3 success + 1 error)
    run_dir = tmp_path / "output" / analysis_key / "run_1"
    result_files = list((run_dir / "results").glob("*.json"))
    assert len(result_files) == 4

    # --- Verify aggregation ---
    agg = json.loads((run_dir / "aggregation.json").read_text())
    assert agg["success_count"] == 3
    assert agg["error_count"] == 1
