"""Prompt building from templates and document fields."""

import json
from typing import Any


def build_prompt(
    template: str,
    source_fields: dict[str, Any],
    field_format: str,
) -> str:
    """Build a complete prompt by substituting document fields into a template.

    Replaces {document} with formatted fields. Appends a JSON instruction
    if the template doesn't already mention JSON (case-insensitive).

    Uses str.replace() for substitution — not str.format() — so curly braces
    in document content won't cause errors.

    Args:
        template: Prompt template with {document} placeholder.
        source_fields: Extracted document fields to format and inject.
        field_format: "key_value" or "json".

    Returns:
        The complete prompt string.
    """
    if field_format == "json":
        document_str = json.dumps(source_fields, indent=2)
    else:
        document_str = _format_key_value(source_fields)

    prompt = template.replace("{document}", document_str)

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
