"""Tests for DocumentClient — MongoDB interactions with source documents."""

from bson import ObjectId


def test_mongo_fixture_smoke(test_db):
    """MongoDB fixtures connect and provide a working database."""
    test_db["smoke"].insert_one({"key": "value"})
    doc = test_db["smoke"].find_one({"key": "value"})
    assert doc["key"] == "value"
