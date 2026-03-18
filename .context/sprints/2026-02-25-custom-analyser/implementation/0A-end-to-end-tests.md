# End-to-End Tests Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use executing-plans to implement this plan task-by-task.

**Goal:** Four E2E test scenarios exercising the full pipeline with real OpenAI API calls and real MongoDB — from CLI entry point through to verified results on disk and in the database.

**Architecture:** Single test file `tests/test_e2e.py` with 4 test functions (happy path, dry run, resume, context length exceeded). Each test writes a YAML config to `tmp_path`, inserts documents into a function-scoped test database, calls `cli.main()` with arguments, then verifies MongoDB state and disk output. Tests are marked `@pytest.mark.e2e` and excluded from default `pytest` runs.

**Tech Stack:** pytest markers, real OpenAI API (gpt-4o-mini), real MongoDB (local), existing `test_db`/`mongo_client` conftest fixtures.

**Scope note — resume aggregation:** The plan scope predicts `aggregation.json` in the resume scenario has `success_count: 5` (re-aggregated over all results). The actual orchestrator only aggregates over newly-processed documents — full re-aggregation was explicitly deferred in chunk 6 post-review as "perf, not correctness." This plan asserts against actual behavior (`success_count: 2`).

---

### Task 1: E2E test infrastructure and shared helpers

**Files:**
- Modify: `pyproject.toml`
- Create: `tests/test_e2e.py`

- [x] **1.1: Register the `e2e` marker and exclude from default runs**

Add marker registration and `addopts` to `pyproject.toml`:

```toml
[tool.pytest.ini_options]
testpaths = ["tests"]
addopts = "-m 'not e2e'"
markers = [
    "e2e: End-to-end tests (require OPENAI_API_KEY and MongoDB)",
]
```

This replaces the existing `[tool.pytest.ini_options]` section. `addopts` ensures `pytest` skips E2E tests by default.

- [x] **1.2: Verify existing tests still run**

Run: `pytest --co -q`

Expected: All 289 existing tests collected, 0 deselected. The `addopts` only deselects tests with the `e2e` marker (none exist yet).

- [x] **1.3: Create `tests/test_e2e.py` with shared infrastructure**

```python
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
```

- [x] **1.4: Verify the test file is collected but deselected by default**

Run: `pytest --co -q`

Expected: 289 tests collected, 0 deselected (test_e2e.py has no test functions yet — just helpers). No errors.

- [x] **1.5: Commit**
  ✓ Done as specified

```bash
git add pyproject.toml tests/test_e2e.py
git commit -m "test(e2e): add marker registration and shared E2E infrastructure"
```

---

### Task 2: Happy path test

**Files:**
- Modify: `tests/test_e2e.py`

- [x] **2.1: Write `test_happy_path`**

Append to `tests/test_e2e.py`:

```python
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
```

**What this exercises:** Config loading → MongoDB queries → real LLM API calls → response parsing → schema validation → per-document writes (MongoDB + disk) → aggregation.

- [x] **2.2: Run the test**

Run: `pytest tests/test_e2e.py::test_happy_path -m e2e -o "addopts=" -v`

Expected: PASS. If OPENAI_API_KEY is not set, SKIPPED. The test makes 3 real API calls to gpt-4o-mini (cost: < $0.001).

**If it fails:** Check the error output. Common issues:
- `OPENAI_API_KEY` not set → test skips (not a failure)
- MongoDB not running → fixture error in `mongo_client`
- Schema validation failure → gpt-4o-mini returned non-conforming JSON (re-run, or check prompt)
- Import error → missing dependency (run `pip install -e .`)

- [x] **2.3: Verify existing tests still pass**

Run: `pytest -q`

Expected: 289 passed. E2E test deselected by addopts.

- [x] **2.4: Commit**
  ✓ Done — 2.2 test skipped (OPENAI_API_KEY not set), which is the expected behavior per plan. 293 existing tests pass, 1 e2e deselected.

```bash
git add tests/test_e2e.py
git commit -m "test(e2e): add happy path scenario"
```

---

### Task 3: Dry run test

**Files:**
- Modify: `tests/test_e2e.py`

- [x] **3.1: Write `test_dry_run`**

Append to `tests/test_e2e.py`:

```python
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
```

**What this exercises:** Config loading → MongoDB queries (preflight only) → pre-flight display → early exit. Verifies no LLM calls are made and no data is written.

- [x] **3.2: Run the test**

Run: `pytest tests/test_e2e.py::test_dry_run -m e2e -o "addopts=" -v`

Expected: PASS. This test makes zero API calls — it only talks to MongoDB during preflight.

- [x] **3.3: Commit**
  ✓ Done — 3.2 test skipped (OPENAI_API_KEY not set), expected behavior per plan.

```bash
git add tests/test_e2e.py
git commit -m "test(e2e): add dry run scenario"
```

---

### Task 4: Resume test

**Files:**
- Modify: `tests/test_e2e.py`

- [x] **4.1: Write `test_resume`**

Append to `tests/test_e2e.py`:

```python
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
```

**What this exercises:** Two-phase run — first a normal run, then `--resume` which detects existing results, skips successful docs, and processes only new ones. Validates the resume detection → status partitioning → skip → write path end-to-end.

- [x] **4.2: Run the test**

Run: `pytest tests/test_e2e.py::test_resume -m e2e -o "addopts=" -v`

Expected: PASS. This test makes 5 real API calls total (3 in phase 1 + 2 in phase 2).

- [x] **4.3: Commit**
  ✓ Done — 4.2 test skipped (OPENAI_API_KEY not set), expected behavior per plan.

```bash
git add tests/test_e2e.py
git commit -m "test(e2e): add resume scenario"
```

---

### Task 5: Context length exceeded test

**Files:**
- Modify: `tests/test_e2e.py`

- [x] **5.1: Write `test_context_length_exceeded`**

Append to `tests/test_e2e.py`:

```python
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
```

**What this exercises:** Non-retriable error handling with a real API error response. The LLM provider returns a context length error for the oversized document, the worker classifies it as non-retriable (no retry wasted), records the error, and the run continues normally for other documents.

- [x] **5.2: Run the test**

Run: `pytest tests/test_e2e.py::test_context_length_exceeded -m e2e -o "addopts=" -v`

Expected: PASS. This test makes 4 API calls (3 succeed, 1 rejected by API). The oversized document prompt will be very large (~1M chars) so the API request for that document may take a moment to fail.

**If the error type is not `context_length_exceeded`:** The OpenAI API may return the error differently than expected. Check the run.log in `tmp_path/output/e2e-context/run_1/run.log` for the actual error classification. The `_classify_error` logic in `llm_client.py` looks for "context_length" in the response body — if OpenAI changed their error message format, the classification may differ.

- [x] **5.3: Run the full E2E suite**

Run: `pytest tests/test_e2e.py -m e2e -o "addopts=" -v`

Expected: 4 passed.

- [x] **5.4: Verify existing tests still pass**

Run: `pytest -q`

Expected: 289 passed. E2E tests deselected.

- [x] **5.5: Commit**
  ✓ Done — All 4 E2E tests collected and skipped (OPENAI_API_KEY not set). 293 existing tests pass, 4 e2e deselected. No deviations.

```bash
git add tests/test_e2e.py
git commit -m "test(e2e): add context length exceeded scenario"
```

---

## Running E2E tests

Default `pytest` excludes E2E tests via `addopts`:

```bash
# Normal test run — E2E excluded
pytest

# Run only E2E tests (requires OPENAI_API_KEY + local MongoDB)
pytest -m e2e -o "addopts=" -v

# Run a single E2E scenario
pytest tests/test_e2e.py::test_happy_path -m e2e -o "addopts=" -v
```

The `-o "addopts="` clears the default marker filter so E2E tests are included.

## Summary

| Task | Tests | What it covers |
|------|-------|----------------|
| 1 | 0 (infrastructure) | Marker, addopts, shared helpers |
| 2 | 1 (`test_happy_path`) | Full pipeline: config → LLM → MongoDB + disk |
| 3 | 1 (`test_dry_run`) | No side effects on dry run |
| 4 | 1 (`test_resume`) | Skip + new docs on resume |
| 5 | 1 (`test_context_length_exceeded`) | Non-retriable error with real API |
| **Total** | **4 E2E tests** | |
