# Database Layer Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use executing-plans to implement this plan task-by-task.

**Goal:** Build the two MongoDB client modules (DocumentClient, AuditClient) plus a config validation addition — all interactions between the application and MongoDB.

**Architecture:** DocumentClient handles the source document collection (queries, field extraction, result write-back). AuditClient handles the `_analysis_runs` collection (run records). Both receive a `pymongo.database.Database` object from outside — they don't manage their own connections. All tests run against a real local MongoDB instance.

**Tech Stack:** pymongo (MongoDB driver), pytest (testing), bson.ObjectId (ID handling)

---

### Task 1: Config validation — random_sample requires limit

**Files:**
- Modify: `tests/test_config.py`
- Modify: `custom_analyser/config.py`

- [x] **1.1: Write failing tests**

Add to `tests/test_config.py` after the existing `test_error_rate_threshold_boundary_values` test:

```python
def test_random_sample_without_limit_rejected(write_config):
    """random_sample=True with limit=0 is a config validation error."""
    config_dict = _minimal_config()
    config_dict["selection"] = {"random_sample": True, "limit": 0}
    with pytest.raises(ValidationError, match="random_sample"):
        load_config(write_config(config_dict))


def test_random_sample_with_limit_accepted(write_config):
    """random_sample=True with limit>0 is valid."""
    config_dict = _minimal_config()
    config_dict["selection"] = {"random_sample": True, "limit": 50}
    config = load_config(write_config(config_dict))
    assert config.selection.random_sample is True
    assert config.selection.limit == 50
```

- [x] **1.2: Run tests to verify they fail**

Run: `pytest tests/test_config.py::test_random_sample_without_limit_rejected tests/test_config.py::test_random_sample_with_limit_accepted -v`

Expected: `test_random_sample_without_limit_rejected` FAILS (no ValidationError raised — config accepts it today). `test_random_sample_with_limit_accepted` PASSES (already valid config).

- [x] **1.3: Implement model_validator on SelectionConfig**

In `custom_analyser/config.py`, add `model_validator` to the pydantic import, then add the validator to `SelectionConfig`:

```python
from pydantic import BaseModel, ConfigDict, Field, model_validator
```

Add to `SelectionConfig` after the field definitions:

```python
    @model_validator(mode="after")
    def _validate_random_sample_requires_limit(self):
        if self.random_sample and self.limit == 0:
            raise ValueError(
                "random_sample requires a limit — set limit > 0 to specify "
                "how many documents to sample"
            )
        return self
```

- [x] **1.4: Run tests to verify they pass**

Run: `pytest tests/test_config.py -v`

Expected: ALL config tests pass, including the 2 new ones.

- [x] **1.5: Commit**
  ⚠️ Deviation — 1.4: Existing parametrized hash test `selection.random_sample-True` failed because setting `random_sample: True` without `limit > 0` now triggers the new validator. Fixed by adding a `limit` fixup in the test body for that specific case. Same test intent preserved.

```bash
git add tests/test_config.py custom_analyser/config.py
git commit -m "feat(config): validate random_sample requires limit > 0"
```

---

### Task 2: MongoDB test fixtures

**Files:**
- Modify: `tests/conftest.py`
- Create: `tests/test_document_client.py`

- [x] **2.1: Add MongoDB fixtures to conftest.py**

Add to `tests/conftest.py`:

```python
import uuid

import pymongo


@pytest.fixture(scope="session")
def mongo_client():
    """Session-scoped MongoDB client — connects once per test session."""
    client = pymongo.MongoClient(
        "mongodb://localhost:27017", serverSelectionTimeoutMS=5000
    )
    client.admin.command("ping")
    yield client
    client.close()


@pytest.fixture
def test_db(mongo_client):
    """Function-scoped test database — unique per test, dropped after."""
    db_name = f"test_custom_analyser_{uuid.uuid4().hex[:8]}"
    db = mongo_client[db_name]
    yield db
    mongo_client.drop_database(db_name)
```

- [x] **2.2: Create test_document_client.py with smoke test**

Create `tests/test_document_client.py`:

```python
"""Tests for DocumentClient — MongoDB interactions with source documents."""

from bson import ObjectId


def test_mongo_fixture_smoke(test_db):
    """MongoDB fixtures connect and provide a working database."""
    test_db["smoke"].insert_one({"key": "value"})
    doc = test_db["smoke"].find_one({"key": "value"})
    assert doc["key"] == "value"
```

- [x] **2.3: Run smoke test**

Run: `pytest tests/test_document_client.py::test_mongo_fixture_smoke -v`

Expected: PASS. If this fails with a connection error, MongoDB is not running locally — start it before continuing.

- [x] **2.4: Commit**
  ✓ Done as specified

```bash
git add tests/conftest.py tests/test_document_client.py
git commit -m "test: add MongoDB fixtures and smoke test"
```

---

### Task 3: DocumentClient skeleton, data types, and _extract_field

**Files:**
- Create: `custom_analyser/document_client.py`
- Modify: `tests/test_document_client.py`

- [x] **3.1: Write _extract_field failing tests**

Add to `tests/test_document_client.py`:

```python
from custom_analyser.document_client import _extract_field


class TestExtractField:
    """Dot-notation field traversal."""

    def test_top_level(self):
        assert _extract_field({"title": "EPA 1990"}, "title") == "EPA 1990"

    def test_nested(self):
        doc = {"metadata": {"jurisdiction": "UK"}}
        assert _extract_field(doc, "metadata.jurisdiction") == "UK"

    def test_deeply_nested(self):
        doc = {"a": {"b": {"c": 42}}}
        assert _extract_field(doc, "a.b.c") == 42

    def test_missing_top_level(self):
        assert _extract_field({"title": "EPA"}, "content") is None

    def test_missing_nested(self):
        assert _extract_field({"metadata": {}}, "metadata.jurisdiction") is None

    def test_missing_intermediate(self):
        assert _extract_field({}, "metadata.jurisdiction") is None

    def test_array_mid_path_returns_none(self):
        doc = {"sections": [{"title": "A"}]}
        assert _extract_field(doc, "sections.title") is None

    def test_array_at_end_preserved(self):
        doc = {"tags": ["a", "b"]}
        assert _extract_field(doc, "tags") == ["a", "b"]

    def test_none_value_preserved(self):
        doc = {"title": None}
        assert _extract_field(doc, "title") is None
```

- [x] **3.2: Run tests to verify they fail**

Run: `pytest tests/test_document_client.py::TestExtractField -v`

Expected: FAIL — `ImportError: cannot import name '_extract_field'`.

- [x] **3.3: Create document_client.py with data types, skeleton, and _extract_field**

Create `custom_analyser/document_client.py`:

```python
"""MongoDB interactions with the source document collection."""

from dataclasses import dataclass
from typing import Any

import pymongo
from bson import ObjectId


@dataclass
class Document:
    """Extracted document ready for processing. See data.md Section 4.1."""

    doc_id: str
    source_fields: dict[str, Any]


@dataclass
class FieldCoverage:
    """Per-field coverage stats. See data.md Section 4.5.1."""

    field: str
    total_docs: int
    docs_with_field: int
    percentage: float


@dataclass
class ExistingResultsInfo:
    """Detection result for existing analysis results on source documents."""

    latest_run_number: int
    config_hash: str


def _extract_field(document: dict, field_path: str) -> Any:
    """Traverse a document using dot-notation to extract a field value.

    Returns None if any key in the path is missing or if an array is
    encountered mid-path (array-in-path fallback — see design.md Section 3).
    """
    parts = field_path.split(".")
    current = document
    for part in parts[:-1]:
        if not isinstance(current, dict) or part not in current:
            return None
        current = current[part]
        if isinstance(current, list):
            return None
    if not isinstance(current, dict):
        return None
    return current.get(parts[-1])


class DocumentClient:
    """Manages all interactions with the source document collection."""

    def __init__(self, db: pymongo.database.Database, collection_name: str):
        self._collection = db[collection_name]
```

- [x] **3.4: Run tests to verify they pass**

Run: `pytest tests/test_document_client.py -v`

Expected: ALL pass (smoke test + 9 extract_field tests).

- [x] **3.5: Commit**
  ✓ Done as specified

```bash
git add custom_analyser/document_client.py tests/test_document_client.py
git commit -m "feat(document_client): data types and field extraction helper"
```

---

### Task 4: count_documents and check_field_coverage

**Files:**
- Modify: `custom_analyser/document_client.py`
- Modify: `tests/test_document_client.py`

- [x] **4.1: Write count_documents failing tests**

Add to `tests/test_document_client.py`:

```python
from custom_analyser.document_client import DocumentClient, FieldCoverage


class TestCountDocuments:

    def test_count_all(self, test_db):
        test_db["docs"].insert_many([{"title": "A"}, {"title": "B"}, {"title": "C"}])
        client = DocumentClient(test_db, "docs")
        assert client.count_documents({}) == 3

    def test_count_with_query(self, test_db):
        test_db["docs"].insert_many([
            {"status": "active"},
            {"status": "active"},
            {"status": "archived"},
        ])
        client = DocumentClient(test_db, "docs")
        assert client.count_documents({"status": "active"}) == 2

    def test_count_empty_collection(self, test_db):
        test_db.create_collection("empty")
        client = DocumentClient(test_db, "empty")
        assert client.count_documents({}) == 0
```

- [x] **4.2: Run tests to verify they fail**

Run: `pytest tests/test_document_client.py::TestCountDocuments -v`

Expected: FAIL — `AttributeError: 'DocumentClient' object has no attribute 'count_documents'`.

- [x] **4.3: Implement count_documents**

Add to the `DocumentClient` class in `custom_analyser/document_client.py`:

```python
    def count_documents(self, query: dict) -> int:
        """Count documents matching the selection query."""
        return self._collection.count_documents(query)
```

- [x] **4.4: Run tests to verify they pass**

Run: `pytest tests/test_document_client.py::TestCountDocuments -v`

Expected: ALL 3 pass.

- [x] **4.5: Write check_field_coverage failing tests**

Add to `tests/test_document_client.py`:

```python
class TestCheckFieldCoverage:

    def test_all_fields_present(self, test_db):
        test_db["docs"].insert_many([
            {"title": "A", "content": "..."},
            {"title": "B", "content": "..."},
        ])
        client = DocumentClient(test_db, "docs")
        coverage = client.check_field_coverage(["title", "content"], {})

        by_field = {fc.field: fc for fc in coverage}
        assert len(by_field) == 2
        assert by_field["title"].total_docs == 2
        assert by_field["title"].docs_with_field == 2
        assert by_field["title"].percentage == 100.0
        assert by_field["content"].docs_with_field == 2

    def test_partial_coverage(self, test_db):
        test_db["docs"].insert_many([
            {"title": "A", "content": "..."},
            {"title": "B"},
        ])
        client = DocumentClient(test_db, "docs")
        coverage = client.check_field_coverage(["title", "content"], {})

        by_field = {fc.field: fc for fc in coverage}
        assert by_field["title"].docs_with_field == 2
        assert by_field["content"].docs_with_field == 1
        assert by_field["content"].percentage == 50.0

    def test_dot_notation_field(self, test_db):
        test_db["docs"].insert_many([
            {"metadata": {"jurisdiction": "UK"}},
            {"metadata": {}},
            {},
        ])
        client = DocumentClient(test_db, "docs")
        coverage = client.check_field_coverage(["metadata.jurisdiction"], {})

        assert coverage[0].field == "metadata.jurisdiction"
        assert coverage[0].total_docs == 3
        assert coverage[0].docs_with_field == 1

    def test_with_query_filter(self, test_db):
        test_db["docs"].insert_many([
            {"title": "A", "status": "active"},
            {"title": "B", "status": "archived"},
        ])
        client = DocumentClient(test_db, "docs")
        coverage = client.check_field_coverage(["title"], {"status": "active"})

        assert coverage[0].total_docs == 1
        assert coverage[0].docs_with_field == 1
```

- [x] **4.6: Run tests to verify they fail**

Run: `pytest tests/test_document_client.py::TestCheckFieldCoverage -v`

Expected: FAIL — `AttributeError: 'DocumentClient' object has no attribute 'check_field_coverage'`.

- [x] **4.7: Implement check_field_coverage**

Add to the `DocumentClient` class in `custom_analyser/document_client.py`:

```python
    def check_field_coverage(
        self, fields: list[str], query: dict
    ) -> list[FieldCoverage]:
        """Check field existence across all matched documents via aggregation.

        Single pipeline: $match → $group with per-field conditional counts.
        Dot-notation fields work natively in MongoDB's $type operator.
        """
        group_stage: dict[str, Any] = {"_id": None, "_total": {"$sum": 1}}
        for i, field in enumerate(fields):
            group_stage[f"_f{i}"] = {
                "$sum": {
                    "$cond": [{"$ne": [{"$type": f"${field}"}, "missing"]}, 1, 0]
                }
            }

        pipeline: list[dict] = [{"$match": query}, {"$group": group_stage}]
        results = list(self._collection.aggregate(pipeline))

        if not results:
            return [FieldCoverage(field=f, total_docs=0, docs_with_field=0, percentage=0.0) for f in fields]

        row = results[0]
        total = row["_total"]
        coverage = []
        for i, field in enumerate(fields):
            count = row[f"_f{i}"]
            pct = (count / total * 100.0) if total > 0 else 0.0
            coverage.append(FieldCoverage(
                field=field, total_docs=total, docs_with_field=count, percentage=pct
            ))
        return coverage
```

- [x] **4.8: Run tests to verify they pass**

Run: `pytest tests/test_document_client.py -v`

Expected: ALL pass (smoke + extract_field + count + coverage).

- [x] **4.9: Commit**
  ✓ Done as specified

```bash
git add custom_analyser/document_client.py tests/test_document_client.py
git commit -m "feat(document_client): count_documents and check_field_coverage"
```

---

### Task 5: sample_documents, detect_existing_results, get_resume_statuses

**Files:**
- Modify: `custom_analyser/document_client.py`
- Modify: `tests/test_document_client.py`

- [x] **5.1: Write sample_documents failing tests**

Add to `tests/test_document_client.py`:

```python
class TestSampleDocuments:

    def test_returns_projected_documents(self, test_db):
        test_db["docs"].insert_many([
            {"title": "A", "content": "...", "extra": "ignored"},
            {"title": "B", "content": "...", "extra": "ignored"},
        ])
        client = DocumentClient(test_db, "docs")
        docs = client.sample_documents({}, ["title", "content"])

        assert len(docs) == 2
        for doc in docs:
            assert "title" in doc
            assert "content" in doc
            assert "extra" not in doc
            assert "_id" in doc

    def test_respects_limit(self, test_db):
        test_db["docs"].insert_many([{"title": str(i)} for i in range(10)])
        client = DocumentClient(test_db, "docs")
        docs = client.sample_documents({}, ["title"], limit=3)
        assert len(docs) == 3

    def test_applies_query(self, test_db):
        test_db["docs"].insert_many([
            {"title": "A", "status": "active"},
            {"title": "B", "status": "archived"},
        ])
        client = DocumentClient(test_db, "docs")
        docs = client.sample_documents({"status": "active"}, ["title"])
        assert len(docs) == 1
        assert docs[0]["title"] == "A"
```

- [x] **5.2: Run tests to verify they fail**

Run: `pytest tests/test_document_client.py::TestSampleDocuments -v`

Expected: FAIL — `AttributeError`.

- [x] **5.3: Implement sample_documents**

Add to the `DocumentClient` class:

```python
    def sample_documents(
        self, query: dict, fields: list[str], limit: int = 100
    ) -> list[dict]:
        """Fetch up to `limit` documents with projection limited to configured fields.

        Returns raw MongoDB documents (dicts). Used for pre-flight inspection:
        array-in-path detection and cost estimation token counting.
        """
        projection = {field: 1 for field in fields}
        cursor = self._collection.find(query, projection).limit(limit)
        return list(cursor)
```

- [x] **5.4: Run tests to verify they pass**

Run: `pytest tests/test_document_client.py::TestSampleDocuments -v`

Expected: ALL 3 pass.

- [x] **5.5: Write detect_existing_results failing tests**

Add to `tests/test_document_client.py`:

```python
class TestDetectExistingResults:

    def test_no_results_returns_none(self, test_db):
        test_db["docs"].insert_one({"title": "A"})
        client = DocumentClient(test_db, "docs")
        assert client.detect_existing_results("classification", {}) is None

    def test_single_run(self, test_db):
        test_db["docs"].insert_one({
            "title": "A",
            "_analysis": {
                "classification": {
                    "run_1": {"status": "success", "config_hash": "abc123"},
                }
            },
        })
        client = DocumentClient(test_db, "docs")
        info = client.detect_existing_results("classification", {})

        assert info is not None
        assert info.latest_run_number == 1
        assert info.config_hash == "abc123"

    def test_multiple_runs_returns_highest(self, test_db):
        test_db["docs"].insert_one({
            "title": "A",
            "_analysis": {
                "classification": {
                    "run_1": {"status": "success", "config_hash": "hash_v1"},
                    "run_2": {"status": "success", "config_hash": "hash_v2"},
                    "run_3": {"status": "success", "config_hash": "hash_v3"},
                }
            },
        })
        client = DocumentClient(test_db, "docs")
        info = client.detect_existing_results("classification", {})

        assert info.latest_run_number == 3
        assert info.config_hash == "hash_v3"

    def test_respects_query_filter(self, test_db):
        test_db["docs"].insert_many([
            {
                "status": "active",
                "_analysis": {"cls": {"run_1": {"status": "success", "config_hash": "h1"}}},
            },
            {"status": "archived"},
        ])
        client = DocumentClient(test_db, "docs")

        info = client.detect_existing_results("cls", {"status": "active"})
        assert info is not None
        assert info.latest_run_number == 1

        info = client.detect_existing_results("cls", {"status": "archived"})
        assert info is None

    def test_different_analysis_key_ignored(self, test_db):
        test_db["docs"].insert_one({
            "_analysis": {
                "other_key": {"run_1": {"status": "success", "config_hash": "h1"}},
            },
        })
        client = DocumentClient(test_db, "docs")
        assert client.detect_existing_results("classification", {}) is None
```

- [x] **5.6: Run tests to verify they fail**

Run: `pytest tests/test_document_client.py::TestDetectExistingResults -v`

Expected: FAIL — `AttributeError`.

- [x] **5.7: Implement detect_existing_results**

Add to the `DocumentClient` class:

```python
    def detect_existing_results(
        self, analysis_key: str, query: dict
    ) -> ExistingResultsInfo | None:
        """Find the highest run number and its config_hash for an analysis key.

        Uses $objectToArray aggregation on source documents. Returns None if no
        documents have results for this analysis key.
        """
        pipeline = [
            {"$match": {**query, f"_analysis.{analysis_key}": {"$exists": True}}},
            {"$project": {"runs": {"$objectToArray": f"$_analysis.{analysis_key}"}}},
            {"$unwind": "$runs"},
            {
                "$addFields": {
                    "run_num": {
                        "$toInt": {
                            "$arrayElemAt": [{"$split": ["$runs.k", "_"]}, 1]
                        }
                    }
                }
            },
            {"$sort": {"run_num": -1}},
            {"$limit": 1},
            {
                "$project": {
                    "_id": 0,
                    "latest_run_number": "$run_num",
                    "config_hash": "$runs.v.config_hash",
                }
            },
        ]
        results = list(self._collection.aggregate(pipeline))
        if not results:
            return None
        row = results[0]
        return ExistingResultsInfo(
            latest_run_number=row["latest_run_number"],
            config_hash=row["config_hash"],
        )
```

- [x] **5.8: Run tests to verify they pass**

Run: `pytest tests/test_document_client.py::TestDetectExistingResults -v`

Expected: ALL 5 pass.

- [x] **5.9: Write get_resume_statuses failing tests**

Add to `tests/test_document_client.py`:

```python
class TestGetResumeStatuses:

    def test_mixed_statuses(self, test_db):
        test_db["docs"].insert_many([
            {
                "_id": ObjectId("000000000000000000000001"),
                "_analysis": {"cls": {"run_1": {"status": "success"}}},
            },
            {
                "_id": ObjectId("000000000000000000000002"),
                "_analysis": {"cls": {"run_1": {"status": "error"}}},
            },
            {"_id": ObjectId("000000000000000000000003")},
        ])
        client = DocumentClient(test_db, "docs")
        statuses = client.get_resume_statuses("cls", "run_1", {})

        assert statuses["000000000000000000000001"] == "success"
        assert statuses["000000000000000000000002"] == "error"
        assert statuses["000000000000000000000003"] is None

    def test_with_query_filter(self, test_db):
        test_db["docs"].insert_many([
            {
                "_id": ObjectId("000000000000000000000001"),
                "status": "active",
                "_analysis": {"cls": {"run_1": {"status": "success"}}},
            },
            {
                "_id": ObjectId("000000000000000000000002"),
                "status": "archived",
            },
        ])
        client = DocumentClient(test_db, "docs")
        statuses = client.get_resume_statuses("cls", "run_1", {"status": "active"})

        assert len(statuses) == 1
        assert statuses["000000000000000000000001"] == "success"

    def test_empty_collection(self, test_db):
        test_db.create_collection("empty")
        client = DocumentClient(test_db, "empty")
        statuses = client.get_resume_statuses("cls", "run_1", {})
        assert statuses == {}
```

- [x] **5.10: Run tests to verify they fail**

Run: `pytest tests/test_document_client.py::TestGetResumeStatuses -v`

Expected: FAIL — `AttributeError`.

- [x] **5.11: Implement get_resume_statuses**

Add to the `DocumentClient` class:

```python
    def get_resume_statuses(
        self, analysis_key: str, run_key: str, query: dict
    ) -> dict[str, str | None]:
        """Get per-document processing status for a specific run.

        Returns {doc_id: status} where status is "success", "error", or None
        (unprocessed). Used for resume partitioning in pre-flight.
        """
        field_path = f"_analysis.{analysis_key}.{run_key}.status"
        projection = {field_path: 1}
        result = {}
        for doc in self._collection.find(query, projection):
            doc_id = str(doc["_id"])
            status = (
                doc.get("_analysis", {})
                .get(analysis_key, {})
                .get(run_key, {})
                .get("status")
            )
            result[doc_id] = status
        return result
```

- [x] **5.12: Run all tests to verify**

Run: `pytest tests/test_document_client.py -v`

Expected: ALL pass.

- [x] **5.13: Commit**
  ✓ Done as specified

```bash
git add custom_analyser/document_client.py tests/test_document_client.py
git commit -m "feat(document_client): sample, detect_existing_results, get_resume_statuses"
```

---

### Task 6: fetch_documents

**Files:**
- Modify: `custom_analyser/document_client.py`
- Modify: `tests/test_document_client.py`

- [x] **6.1: Write fetch_documents failing tests**

Add to `tests/test_document_client.py`:

```python
from custom_analyser.document_client import Document


class TestFetchDocuments:

    def test_basic_fetch_with_extraction(self, test_db):
        test_db["docs"].insert_many([
            {"title": "A", "content": "...", "extra": "ignored"},
            {"title": "B", "content": "...", "extra": "ignored"},
        ])
        client = DocumentClient(test_db, "docs")
        docs = client.fetch_documents({}, ["title", "content"])

        assert len(docs) == 2
        for doc in docs:
            assert isinstance(doc, Document)
            assert "title" in doc.source_fields
            assert "content" in doc.source_fields
            assert "extra" not in doc.source_fields
            assert len(doc.doc_id) == 24  # ObjectId hex string

    def test_dot_notation_extraction(self, test_db):
        test_db["docs"].insert_one({"metadata": {"jurisdiction": "UK"}, "title": "A"})
        client = DocumentClient(test_db, "docs")
        docs = client.fetch_documents({}, ["title", "metadata.jurisdiction"])

        assert docs[0].source_fields["title"] == "A"
        assert docs[0].source_fields["metadata.jurisdiction"] == "UK"

    def test_missing_field_extracted_as_none(self, test_db):
        test_db["docs"].insert_one({"title": "A"})
        client = DocumentClient(test_db, "docs")
        docs = client.fetch_documents({}, ["title", "content"])

        assert docs[0].source_fields["title"] == "A"
        assert docs[0].source_fields["content"] is None

    def test_with_limit(self, test_db):
        test_db["docs"].insert_many([{"title": str(i)} for i in range(10)])
        client = DocumentClient(test_db, "docs")
        docs = client.fetch_documents({}, ["title"], limit=3)
        assert len(docs) == 3

    def test_with_query(self, test_db):
        test_db["docs"].insert_many([
            {"title": "A", "status": "active"},
            {"title": "B", "status": "archived"},
        ])
        client = DocumentClient(test_db, "docs")
        docs = client.fetch_documents({"status": "active"}, ["title"])

        assert len(docs) == 1
        assert docs[0].source_fields["title"] == "A"

    def test_with_skip_doc_ids(self, test_db):
        test_db["docs"].insert_many([
            {"_id": ObjectId("000000000000000000000001"), "title": "A"},
            {"_id": ObjectId("000000000000000000000002"), "title": "B"},
            {"_id": ObjectId("000000000000000000000003"), "title": "C"},
        ])
        client = DocumentClient(test_db, "docs")
        docs = client.fetch_documents(
            {}, ["title"],
            skip_doc_ids=["000000000000000000000001", "000000000000000000000003"],
        )

        assert len(docs) == 1
        assert docs[0].source_fields["title"] == "B"

    def test_random_sample(self, test_db):
        test_db["docs"].insert_many([{"title": str(i)} for i in range(20)])
        client = DocumentClient(test_db, "docs")
        docs = client.fetch_documents({}, ["title"], limit=5, random_sample=True)

        assert len(docs) == 5
        # All docs should have valid extracted fields
        for doc in docs:
            assert doc.source_fields["title"] is not None
```

- [x] **6.2: Run tests to verify they fail**

Run: `pytest tests/test_document_client.py::TestFetchDocuments -v`

Expected: FAIL — `AttributeError`.

- [x] **6.3: Implement fetch_documents**

Add to the `DocumentClient` class:

```python
    def fetch_documents(
        self,
        query: dict,
        fields: list[str],
        limit: int = 0,
        random_sample: bool = False,
        skip_doc_ids: list[str] | None = None,
    ) -> list[Document]:
        """Fetch documents and extract configured fields.

        Normal mode: find() with optional limit. Random mode: aggregate with
        $sample. skip_doc_ids excludes already-successful documents on resume.
        """
        effective_query = dict(query)
        if skip_doc_ids:
            effective_query["_id"] = {
                "$nin": [ObjectId(doc_id) for doc_id in skip_doc_ids]
            }

        projection = {field: 1 for field in fields}

        if random_sample:
            pipeline: list[dict] = [
                {"$match": effective_query},
                {"$sample": {"size": limit}},
                {"$project": {**projection, "_id": 1}},
            ]
            cursor = self._collection.aggregate(pipeline)
        else:
            cursor = self._collection.find(effective_query, projection)
            if limit > 0:
                cursor = cursor.limit(limit)

        documents = []
        for doc in cursor:
            source_fields = {field: _extract_field(doc, field) for field in fields}
            documents.append(
                Document(doc_id=str(doc["_id"]), source_fields=source_fields)
            )
        return documents
```

- [x] **6.4: Run all tests to verify**

Run: `pytest tests/test_document_client.py -v`

Expected: ALL pass.

- [x] **6.5: Commit**
  ✓ Done as specified

```bash
git add custom_analyser/document_client.py tests/test_document_client.py
git commit -m "feat(document_client): fetch_documents with extraction, limit, random, skip"
```

---

### Task 7: write_result

**Files:**
- Modify: `custom_analyser/document_client.py`
- Modify: `tests/test_document_client.py`

- [x] **7.1: Write write_result failing tests**

Add to `tests/test_document_client.py`:

```python
class TestWriteResult:

    def _make_result(self, **overrides):
        """Minimal per-document result dict (data.md Section 1.1)."""
        base = {
            "status": "success",
            "result": {"doc_type": "regulation"},
            "error": None,
            "processed_at": "2026-03-01T12:00:00Z",
            "config_hash": "abc123",
            "model": "openai/gpt-4o-mini",
            "tokens": {"input": 100, "output": 50},
            "duration_ms": 500,
            "retries": 0,
        }
        base.update(overrides)
        return base

    def test_basic_write(self, test_db):
        doc_id = test_db["docs"].insert_one({"title": "A"}).inserted_id
        client = DocumentClient(test_db, "docs")
        result = self._make_result()

        client.write_result(str(doc_id), "cls", "run_1", result)

        doc = test_db["docs"].find_one({"_id": doc_id})
        assert doc["_analysis"]["cls"]["run_1"]["status"] == "success"
        assert doc["_analysis"]["cls"]["run_1"]["config_hash"] == "abc123"
        assert doc["title"] == "A"  # original data untouched

    def test_write_with_runs_to_unset(self, test_db):
        doc_id = test_db["docs"].insert_one({
            "title": "A",
            "_analysis": {
                "cls": {
                    "run_1": {"status": "success", "config_hash": "old1"},
                    "run_2": {"status": "success", "config_hash": "old2"},
                }
            },
        }).inserted_id
        client = DocumentClient(test_db, "docs")
        result = self._make_result(config_hash="new_hash")

        client.write_result(
            str(doc_id), "cls", "run_3", result, runs_to_unset=["run_1"]
        )

        doc = test_db["docs"].find_one({"_id": doc_id})
        assert "run_1" not in doc["_analysis"]["cls"]  # unset
        assert "run_2" in doc["_analysis"]["cls"]  # kept
        assert doc["_analysis"]["cls"]["run_3"]["config_hash"] == "new_hash"

    def test_write_preserves_other_analysis_keys(self, test_db):
        doc_id = test_db["docs"].insert_one({
            "_analysis": {
                "other_key": {"run_1": {"status": "success"}},
            },
        }).inserted_id
        client = DocumentClient(test_db, "docs")
        result = self._make_result()

        client.write_result(str(doc_id), "cls", "run_1", result)

        doc = test_db["docs"].find_one({"_id": doc_id})
        assert doc["_analysis"]["other_key"]["run_1"]["status"] == "success"
        assert doc["_analysis"]["cls"]["run_1"]["status"] == "success"

    def test_write_error_result(self, test_db):
        doc_id = test_db["docs"].insert_one({"title": "A"}).inserted_id
        client = DocumentClient(test_db, "docs")
        result = self._make_result(
            status="error",
            result=None,
            error={
                "type": "timeout",
                "message": "Request timed out",
                "retriable": True,
                "attempts": 4,
            },
        )

        client.write_result(str(doc_id), "cls", "run_1", result)

        doc = test_db["docs"].find_one({"_id": doc_id})
        assert doc["_analysis"]["cls"]["run_1"]["status"] == "error"
        assert doc["_analysis"]["cls"]["run_1"]["error"]["type"] == "timeout"
```

- [x] **7.2: Run tests to verify they fail**

Run: `pytest tests/test_document_client.py::TestWriteResult -v`

Expected: FAIL — `AttributeError`.

- [x] **7.3: Implement write_result**

Add to the `DocumentClient` class:

```python
    def write_result(
        self,
        doc_id: str,
        analysis_key: str,
        run_key: str,
        result: dict,
        runs_to_unset: list[str] | None = None,
    ) -> None:
        """Write a per-document result to the source document.

        Single atomic update_one with $set for the new result and optional
        $unset for old runs (version cap enforcement). The orchestrator
        calculates which runs to unset.
        """
        update: dict[str, Any] = {
            "$set": {f"_analysis.{analysis_key}.{run_key}": result}
        }
        if runs_to_unset:
            update["$unset"] = {
                f"_analysis.{analysis_key}.{run}": "" for run in runs_to_unset
            }
        self._collection.update_one({"_id": ObjectId(doc_id)}, update)
```

- [x] **7.4: Run all tests to verify**

Run: `pytest tests/test_document_client.py -v`

Expected: ALL pass.

- [x] **7.5: Commit**
  ✓ Done as specified

```bash
git add custom_analyser/document_client.py tests/test_document_client.py
git commit -m "feat(document_client): write_result with atomic set/unset"
```

---

### Task 8: AuditClient

**Files:**
- Create: `custom_analyser/audit_client.py`
- Create: `tests/test_audit_client.py`

- [x] **8.1: Write AuditClient failing tests**

Create `tests/test_audit_client.py`:

```python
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
```

- [x] **8.2: Run tests to verify they fail**

Run: `pytest tests/test_audit_client.py -v`

Expected: FAIL — `ModuleNotFoundError: No module named 'custom_analyser.audit_client'`.

- [x] **8.3: Implement AuditClient**

Create `custom_analyser/audit_client.py`:

```python
"""Manages the _analysis_runs audit log collection."""

from typing import Any

import pymongo


class AuditClient:
    """Manages the _analysis_runs collection for run audit records.

    See data.md Section 5 for the record schema and index definition.
    """

    COLLECTION_NAME = "_analysis_runs"

    def __init__(self, db: pymongo.database.Database):
        self._collection = db[self.COLLECTION_NAME]

    def ensure_index(self) -> None:
        """Create the compound index if it doesn't exist.

        Index: { analysis_key: 1, run_number: -1 }
        """
        self._collection.create_index(
            [("analysis_key", pymongo.ASCENDING), ("run_number", pymongo.DESCENDING)]
        )

    def create_run_record(self, record: dict[str, Any]) -> None:
        """Insert a new run record. Called at run start."""
        self._collection.insert_one(record)

    def update_run_record(
        self, analysis_key: str, run_number: int, updates: dict[str, Any]
    ) -> None:
        """Update an existing run record. Called at completion/interruption."""
        self._collection.update_one(
            {"analysis_key": analysis_key, "run_number": run_number},
            {"$set": updates},
        )

    def get_config_snapshot(
        self, analysis_key: str, run_number: int
    ) -> dict | None:
        """Get the full config_snapshot for a specific run.

        Used for resume mismatch diff display.
        """
        doc = self._collection.find_one(
            {"analysis_key": analysis_key, "run_number": run_number},
            {"config_snapshot": 1, "_id": 0},
        )
        if doc is None:
            return None
        return doc["config_snapshot"]

    def get_run_metadata(
        self, analysis_key: str, run_number: int
    ) -> dict | None:
        """Get run metadata for overwrite confirmation display.

        Returns run_number, status, counts, started_at, completed_at.
        """
        doc = self._collection.find_one(
            {"analysis_key": analysis_key, "run_number": run_number},
            {
                "_id": 0,
                "run_number": 1,
                "status": 1,
                "counts": 1,
                "started_at": 1,
                "completed_at": 1,
            },
        )
        return doc
```

- [x] **8.4: Run tests to verify they pass**

Run: `pytest tests/test_audit_client.py -v`

Expected: ALL pass.

- [x] **8.5: Run the full test suite**

Run: `pytest -v`

Expected: ALL tests pass across all modules (config, prompt_builder, response_parser, schema_validator, document_client, audit_client).

- [x] **8.6: Commit**
  ✓ Done as specified

```bash
git add custom_analyser/audit_client.py tests/test_audit_client.py
git commit -m "feat(audit_client): run record CRUD and index management"
```
