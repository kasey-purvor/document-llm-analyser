"""Schema validation for LLM responses.

Translates simplified YAML schema definitions to JSON Schema and validates
LLM responses against them using the jsonschema library.
"""

import jsonschema
from typing import Any


def build_json_schema(output_schema_config: dict[str, Any]) -> dict:
    """Convert simplified YAML output schema config to a full JSON Schema dict.

    All defined fields become required properties. Extra fields in the
    response are allowed (no additionalProperties restriction).

    Supported types: string, number, integer, boolean, array, object.
    Supported constraints: enum (strings), nested properties (objects),
    items (arrays).

    See data.md Section 2.6 for the YAML syntax.

    Args:
        output_schema_config: The output_schema dict from config, where
            keys are field names and values are field definitions with
            at least a 'type' key.

    Returns:
        A JSON Schema dict suitable for jsonschema.validate().
    """
    properties = {}
    required = list(output_schema_config.keys())

    for name, defn in output_schema_config.items():
        properties[name] = _field_to_schema(defn)

    return {
        "type": "object",
        "properties": properties,
        "required": required,
    }


def _field_to_schema(field_def: dict) -> dict:
    """Convert a single field definition to its JSON Schema representation."""
    schema: dict[str, Any] = {"type": field_def["type"]}

    if "enum" in field_def:
        schema["enum"] = field_def["enum"]

    if "properties" in field_def:
        nested = build_json_schema(field_def["properties"])
        schema["properties"] = nested["properties"]
        schema["required"] = nested["required"]

    if "items" in field_def:
        schema["items"] = _field_to_schema(field_def["items"])

    return schema


class SchemaValidationError(Exception):
    """LLM response doesn't match the expected output schema.

    Attributes:
        message: Human-readable description of the validation failure.
    """

    def __init__(self, message: str):
        self.message = message
        super().__init__(message)


def validate_response(data: dict, json_schema: dict) -> None:
    """Validate parsed LLM response data against a JSON Schema.

    Args:
        data: The parsed response dict to validate.
        json_schema: JSON Schema dict (from build_json_schema).

    Raises:
        SchemaValidationError: If validation fails, with a descriptive message.
    """
    try:
        jsonschema.validate(data, json_schema)
    except jsonschema.ValidationError as e:
        raise SchemaValidationError(e.message) from e
