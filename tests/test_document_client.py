"""Tests for DocumentClient — MongoDB interactions with source documents."""

from bson import ObjectId

from custom_analyser.document_client import DocumentClient, FieldCoverage, _extract_field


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
