"""Tests for schema validator."""

import pytest

from custom_analyser.schema_validator import SchemaValidationError, build_json_schema, validate_response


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


# --- Response validation ---


def test_validate_response_valid():
    """Valid response matching schema passes without raising."""
    schema = build_json_schema({
        "doc_type": {"type": "string"},
        "score": {"type": "number"},
    })
    validate_response({"doc_type": "regulation", "score": 0.9}, schema)


def test_validate_response_extra_fields_allowed():
    """Extra fields not in schema are accepted (no additionalProperties restriction)."""
    schema = build_json_schema({"doc_type": {"type": "string"}})
    validate_response({"doc_type": "regulation", "extra_field": "ok"}, schema)


def test_validate_response_missing_required_field():
    """Missing required field raises SchemaValidationError."""
    schema = build_json_schema({
        "doc_type": {"type": "string"},
        "score": {"type": "number"},
    })
    with pytest.raises(SchemaValidationError) as exc_info:
        validate_response({"doc_type": "regulation"}, schema)
    assert "score" in exc_info.value.message


def test_validate_response_wrong_type():
    """Wrong value type raises SchemaValidationError."""
    schema = build_json_schema({"score": {"type": "number"}})
    with pytest.raises(SchemaValidationError) as exc_info:
        validate_response({"score": "not a number"}, schema)
    assert "number" in exc_info.value.message or "score" in exc_info.value.message


def test_validate_response_invalid_enum_value():
    """Value not in enum raises SchemaValidationError."""
    schema = build_json_schema({
        "doc_type": {"type": "string", "enum": ["a", "b"]},
    })
    with pytest.raises(SchemaValidationError):
        validate_response({"doc_type": "c"}, schema)


def test_validate_response_nested_object_invalid():
    """Invalid nested object field raises SchemaValidationError."""
    schema = build_json_schema({
        "classification": {
            "type": "object",
            "properties": {
                "category": {"type": "string"},
            },
        },
    })
    with pytest.raises(SchemaValidationError):
        validate_response({"classification": {"category": 42}}, schema)
