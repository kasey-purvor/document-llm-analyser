"""Tests for DocumentClient — MongoDB interactions with source documents."""

from bson import ObjectId

from custom_analyser.document_client import Document, DocumentClient, FieldCoverage, _extract_field


def test_mongo_fixture_smoke(test_db):
    """MongoDB fixtures connect and provide a working database."""
    test_db["smoke"].insert_one({"key": "value"})
    doc = test_db["smoke"].find_one({"key": "value"})
    assert doc["key"] == "value"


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

    def test_finds_highest_across_documents(self, test_db):
        """Pipeline finds global max even when docs have different run subsets."""
        test_db["docs"].insert_many([
            {"_analysis": {"cls": {
                "run_1": {"status": "success", "config_hash": "h1"},
            }}},
            {"_analysis": {"cls": {
                "run_1": {"status": "success", "config_hash": "h1"},
                "run_2": {"status": "success", "config_hash": "h2"},
            }}},
        ])
        client = DocumentClient(test_db, "docs")
        info = client.detect_existing_results("cls", {})

        assert info.latest_run_number == 2
        assert info.config_hash == "h2"

    def test_different_analysis_key_ignored(self, test_db):
        test_db["docs"].insert_one({
            "_analysis": {
                "other_key": {"run_1": {"status": "success", "config_hash": "h1"}},
            },
        })
        client = DocumentClient(test_db, "docs")
        assert client.detect_existing_results("classification", {}) is None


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

    def test_skip_doc_ids_preserves_id_filter(self, test_db):
        """skip_doc_ids doesn't overwrite an existing _id filter in the query."""
        test_db["docs"].insert_many([
            {"_id": ObjectId("000000000000000000000001"), "title": "A"},
            {"_id": ObjectId("000000000000000000000002"), "title": "B"},
            {"_id": ObjectId("000000000000000000000003"), "title": "C"},
        ])
        client = DocumentClient(test_db, "docs")
        # Query restricts to first two docs, skip_doc_ids excludes one of them
        docs = client.fetch_documents(
            {"_id": {"$in": [
                ObjectId("000000000000000000000001"),
                ObjectId("000000000000000000000002"),
            ]}},
            ["title"],
            skip_doc_ids=["000000000000000000000001"],
        )
        # Should get only doc 2 (doc 1 skipped, doc 3 excluded by query)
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
