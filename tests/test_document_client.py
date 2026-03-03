"""Tests for DocumentClient — MongoDB interactions with source documents."""

from bson import ObjectId

from custom_analyser.document_client import _extract_field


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
