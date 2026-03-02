"""Tests for schema validator."""

from custom_analyser.schema_validator import build_json_schema


# --- JSON Schema translation ---


def test_build_json_schema_basic_types():
    """Converts basic field types to JSON Schema with all fields required."""
    config = {
        "name": {"type": "string"},
        "count": {"type": "integer"},
        "score": {"type": "number"},
        "active": {"type": "boolean"},
    }
    schema = build_json_schema(config)

    assert schema["type"] == "object"
    assert schema["properties"]["name"]["type"] == "string"
    assert schema["properties"]["count"]["type"] == "integer"
    assert schema["properties"]["score"]["type"] == "number"
    assert schema["properties"]["active"]["type"] == "boolean"
    assert sorted(schema["required"]) == ["active", "count", "name", "score"]


def test_build_json_schema_with_enum():
    """Enum constraint is passed through to JSON Schema."""
    config = {
        "doc_type": {
            "type": "string",
            "enum": ["regulation", "statute", "guidance"],
        },
    }
    schema = build_json_schema(config)

    assert schema["properties"]["doc_type"]["enum"] == [
        "regulation",
        "statute",
        "guidance",
    ]


def test_build_json_schema_nested_object():
    """Nested object creates nested JSON Schema with its own properties and required."""
    config = {
        "classification": {
            "type": "object",
            "properties": {
                "category": {"type": "string"},
                "confidence": {"type": "number"},
            },
        },
    }
    schema = build_json_schema(config)
    nested = schema["properties"]["classification"]

    assert nested["type"] == "object"
    assert nested["properties"]["category"]["type"] == "string"
    assert nested["properties"]["confidence"]["type"] == "number"
    assert sorted(nested["required"]) == ["category", "confidence"]


def test_build_json_schema_array_simple():
    """Array with simple item type."""
    config = {
        "tags": {"type": "array", "items": {"type": "string"}},
    }
    schema = build_json_schema(config)

    assert schema["properties"]["tags"]["type"] == "array"
    assert schema["properties"]["tags"]["items"]["type"] == "string"


def test_build_json_schema_array_of_objects():
    """Array with object items creates nested schema."""
    config = {
        "references": {
            "type": "array",
            "items": {
                "type": "object",
                "properties": {
                    "title": {"type": "string"},
                    "page": {"type": "integer"},
                },
            },
        },
    }
    schema = build_json_schema(config)
    items = schema["properties"]["references"]["items"]

    assert items["type"] == "object"
    assert items["properties"]["title"]["type"] == "string"
    assert sorted(items["required"]) == ["page", "title"]


def test_build_json_schema_single_field():
    """Single-field schema works correctly."""
    config = {"result": {"type": "string"}}
    schema = build_json_schema(config)

    assert schema["required"] == ["result"]
    assert schema["properties"]["result"]["type"] == "string"
