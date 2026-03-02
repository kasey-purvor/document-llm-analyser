"""Prompt building from templates and document fields."""

import json
from typing import Any


def build_prompt(
    template: str,
    source_fields: dict[str, Any],
    field_format: str,
    json_schema: dict | None = None,
) -> str:
    """Build a complete prompt by substituting document fields into a template.

    Replaces {document} with formatted fields and {schema} with the JSON
    Schema (if provided). Appends a JSON instruction if the template doesn't
    already mention JSON (case-insensitive).

    Uses str.replace() for substitution — not str.format() — so curly braces
    in document content won't cause errors.

    Args:
        template: Prompt template with {document} placeholder.
        source_fields: Extracted document fields to format and inject.
        field_format: "key_value" or "json".
        json_schema: JSON Schema dict for the {schema} placeholder. None if
            no output schema is configured.

    Returns:
        The complete prompt string.

    Raises:
        ValueError: If {schema} placeholder and json_schema presence are inconsistent
            (one present without the other).
    """
    has_placeholder = "{schema}" in template
    has_schema = json_schema is not None
    if has_placeholder and not has_schema:
        raise ValueError(
            "Prompt template contains {schema} placeholder but no output_schema "
            "is defined in config"
        )
    if has_schema and not has_placeholder:
        raise ValueError(
            "output_schema is defined in config but prompt template has no "
            "{schema} placeholder"
        )

    if field_format == "json":
        document_str = json.dumps(source_fields, indent=2)
    else:
        document_str = _format_key_value(source_fields)

    prompt = template.replace("{document}", document_str)

    if has_schema:
        prompt = prompt.replace("{schema}", json.dumps(json_schema, indent=2))

    if "json" not in template.lower():
        prompt += "\n\nRespond with valid JSON."

    return prompt


def _format_key_value(fields: dict[str, Any]) -> str:
    """Format fields as 'key: value' pairs, one per line."""
    lines = []
    for key, value in fields.items():
        lines.append(f"{key}: {_serialize_value(value)}")
    return "\n".join(lines)


def _serialize_value(value: Any) -> str:
    """Serialize a field value to string for key_value format.

    Strings are returned as-is. Everything else is JSON-serialized
    (None → "null", True → "true", dicts/lists → compact JSON).
    """
    if isinstance(value, str):
        return value
    return json.dumps(value)
