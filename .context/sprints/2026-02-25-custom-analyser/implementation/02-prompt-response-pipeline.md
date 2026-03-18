# Prompt & Response Pipeline Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use executing-plans to implement this plan task-by-task.

**Goal:** Build the three stateless data transformation components — prompt builder, response parser, and schema validator — that form the pipeline between config/documents and LLM communication.

**Architecture:** Three independent modules with no external service dependencies. Prompt builder assembles prompts from templates + document fields. Response parser extracts structured data from raw LLM responses. Schema validator translates YAML schema config to JSON Schema and validates responses against it. All pure input/output — no HTTP, no MongoDB, no state.

**Tech Stack:** Python 3.11, `jsonschema` library (already installed via pyproject.toml), `json` stdlib

**Prerequisites:**
- Conda environment `document_llm_analyser` activated
- Chunk 1 complete (`custom_analyser/config.py`, 35 passing tests)

---

### Task 1: Prompt Builder — Core (TDD)

**Files:**
- Create: `tests/test_prompt_builder.py`
- Create: `custom_analyser/prompt_builder.py`

**Reference:**
- Prompt template mechanism: `.context/architecture.md` Section 2.6
- Field format options: `.context/data.md` Section 2.4

- [x] **1.1: Write failing tests for field formatting and JSON auto-append**

Create `tests/test_prompt_builder.py`:
```python
"""Tests for prompt builder."""

import json

from custom_analyser.prompt_builder import build_prompt


# --- Field formatting ---


def test_build_prompt_key_value_format():
    """key_value format renders each field as 'name: value' on separate lines."""
    result = build_prompt(
        template="Classify this JSON document:\n{document}",
        source_fields={"title": "Test Doc", "content": "Some text"},
        field_format="key_value",
    )
    assert "title: Test Doc" in result
    assert "content: Some text" in result
    assert "Classify this JSON document:" in result


def test_build_prompt_json_format():
    """json format renders fields as a pretty-printed JSON object."""
    result = build_prompt(
        template="Classify this JSON document:\n{document}",
        source_fields={"title": "Test Doc", "content": "Some text"},
        field_format="json",
    )
    doc_part = result.split("Classify this JSON document:\n", 1)[1]
    parsed = json.loads(doc_part)
    assert parsed == {"title": "Test Doc", "content": "Some text"}


def test_build_prompt_key_value_non_string_values():
    """key_value format serializes numbers, None, bools, dicts, and lists."""
    result = build_prompt(
        template="Document JSON:\n{document}",
        source_fields={
            "count": 42,
            "score": 0.95,
            "active": True,
            "missing": None,
            "tags": ["a", "b"],
            "meta": {"key": "val"},
        },
        field_format="key_value",
    )
    assert "count: 42" in result
    assert "score: 0.95" in result
    assert "active: true" in result
    assert "missing: null" in result
    assert 'tags: ["a", "b"]' in result
    assert 'meta: {"key": "val"}' in result


def test_build_prompt_preserves_field_order():
    """Fields appear in the order they were provided."""
    fields = {"alpha": "first", "beta": "second", "gamma": "third"}
    result = build_prompt(
        template="JSON:\n{document}",
        source_fields=fields,
        field_format="key_value",
    )
    alpha_pos = result.index("alpha:")
    beta_pos = result.index("beta:")
    gamma_pos = result.index("gamma:")
    assert alpha_pos < beta_pos < gamma_pos


def test_build_prompt_curly_braces_in_content():
    """Content with curly braces doesn't break substitution (str.replace, not str.format)."""
    result = build_prompt(
        template="Classify this JSON:\n{document}",
        source_fields={"content": "function() { return {}; }"},
        field_format="key_value",
    )
    assert "function() { return {}; }" in result


# --- JSON auto-append ---


def test_build_prompt_appends_json_instruction():
    """Appends JSON instruction when template doesn't contain 'JSON'."""
    result = build_prompt(
        template="Analyse:\n{document}",
        source_fields={"title": "Test"},
        field_format="key_value",
    )
    assert result.endswith("\n\nRespond with valid JSON.")


def test_build_prompt_no_append_when_json_in_template():
    """Skips JSON instruction when template already mentions 'JSON'."""
    result = build_prompt(
        template="Return JSON for:\n{document}",
        source_fields={"title": "Test"},
        field_format="key_value",
    )
    assert "Respond with valid JSON." not in result


def test_build_prompt_json_check_case_insensitive():
    """JSON keyword check is case-insensitive."""
    result = build_prompt(
        template="Return json for:\n{document}",
        source_fields={"title": "Test"},
        field_format="key_value",
    )
    assert "Respond with valid JSON." not in result
```

- [x] **1.2: Run tests, verify they fail**

Run: `pytest tests/test_prompt_builder.py -v`

Expected: FAIL — `ModuleNotFoundError: No module named 'custom_analyser.prompt_builder'`

- [x] **1.3: Implement `custom_analyser/prompt_builder.py`**

```python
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
```

- [x] **1.4: Run tests, verify they pass**

Run: `pytest tests/test_prompt_builder.py -v`

Expected: All 9 tests PASS.

- [x] **1.5: Commit**

```bash
git add custom_analyser/prompt_builder.py tests/test_prompt_builder.py
git commit -m "feat: prompt builder with field formatting and JSON auto-append"
```

  ✓ Done — 1.4 plan predicted 9 tests but test code defines 8 test functions (plan miscount, not a missing test). All 8 pass.

---

### Task 2: Prompt Builder — Schema Integration (TDD)

**Files:**
- Modify: `tests/test_prompt_builder.py`
- Modify: `custom_analyser/prompt_builder.py`

**Reference:**
- Schema/prompt consistency: PLAN.md Chunk 02 Scope
- Schema validator output: `.context/architecture.md` Section 2.3

- [x] **2.1: Write failing tests for schema substitution and consistency**

Add `import pytest` at the top of `tests/test_prompt_builder.py` (below existing imports).

Add these tests at the end of `tests/test_prompt_builder.py`:
```python
# --- Schema substitution ---


def test_build_prompt_schema_substitution():
    """JSON schema is injected at {schema} placeholder as formatted JSON."""
    schema = {
        "type": "object",
        "properties": {"doc_type": {"type": "string"}},
        "required": ["doc_type"],
    }
    result = build_prompt(
        template="Classify:\n{document}\nSchema:\n{schema}\nReturn JSON.",
        source_fields={"title": "Test"},
        field_format="key_value",
        json_schema=schema,
    )
    assert '"doc_type"' in result
    assert '"type": "string"' in result
    assert "title: Test" in result


def test_build_prompt_schema_placeholder_without_schema_errors():
    """{schema} in template without json_schema raises ValueError."""
    with pytest.raises(ValueError, match="schema"):
        build_prompt(
            template="Classify:\n{document}\n{schema}",
            source_fields={"title": "Test"},
            field_format="key_value",
        )


def test_build_prompt_schema_without_placeholder_errors():
    """json_schema provided without {schema} in template raises ValueError."""
    schema = {"type": "object", "properties": {}, "required": []}
    with pytest.raises(ValueError, match="schema"):
        build_prompt(
            template="Classify this JSON:\n{document}",
            source_fields={"title": "Test"},
            field_format="key_value",
            json_schema=schema,
        )


def test_build_prompt_no_schema_no_placeholder():
    """Neither schema nor {schema} placeholder is fine."""
    result = build_prompt(
        template="Classify this JSON:\n{document}",
        source_fields={"title": "Test"},
        field_format="key_value",
    )
    assert "title: Test" in result
```

- [x] **2.2: Run tests, verify new schema tests fail**

Run: `pytest tests/test_prompt_builder.py -v`

Expected:
- 9 Task 1 tests — PASS
- `test_build_prompt_schema_substitution` — **FAIL** (`TypeError: build_prompt() got an unexpected keyword argument 'json_schema'`)
- `test_build_prompt_schema_placeholder_without_schema_errors` — **FAIL** (no validation yet)
- `test_build_prompt_schema_without_placeholder_errors` — **FAIL** (`TypeError`)
- `test_build_prompt_no_schema_no_placeholder` — PASS (no schema arg, same as before)

3 new tests should fail.

- [x] **2.3: Add schema support to `build_prompt` in `custom_analyser/prompt_builder.py`**

Change the function signature from:
```python
def build_prompt(
    template: str,
    source_fields: dict[str, Any],
    field_format: str,
) -> str:
```
to:
```python
def build_prompt(
    template: str,
    source_fields: dict[str, Any],
    field_format: str,
    json_schema: dict | None = None,
) -> str:
```

Update the docstring `Args:` section — add:
```
        json_schema: JSON Schema dict for the {schema} placeholder. None if
            no output schema is configured.
```

Add `Raises:` section to docstring:
```
    Raises:
        ValueError: If {schema} placeholder and json_schema presence are inconsistent
            (one present without the other).
```

Add schema consistency check **at the start of the function body**, before field formatting:
```python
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
```

Add schema substitution **after the `{document}` substitution**, before the JSON auto-append:
```python
    if has_schema:
        prompt = prompt.replace("{schema}", json.dumps(json_schema, indent=2))
```

- [x] **2.4: Run tests, verify all pass**

Run: `pytest tests/test_prompt_builder.py -v`

Expected: All 13 tests PASS.

- [x] **2.5: Commit**

```bash
git add custom_analyser/prompt_builder.py tests/test_prompt_builder.py
git commit -m "feat: prompt builder schema substitution with consistency validation"
```

  ✓ Done — 2.2 plan predicted "9 Task 1 tests" but actual is 8 (same miscount from Task 1). 12 total tests pass (8 + 4 schema).

---

### Task 3: Response Parser (TDD)

**Files:**
- Create: `tests/test_response_parser.py`
- Create: `custom_analyser/response_parser.py`

**Reference:**
- RawLLMResponse contract: `.context/data.md` Section 4.3
- ParsedResult contract: `.context/data.md` Section 4.4
- Error types: `.context/data.md` Section 1.2

- [x] **3.1: Write failing tests**

Create `tests/test_response_parser.py`:
```python
"""Tests for response parser."""

import pytest

from custom_analyser.response_parser import (
    ParseError,
    ParsedResult,
    RawLLMResponse,
    parse_response,
)


def _make_raw(content, finish_reason="stop", doc_id="doc_abc123"):
    """Build a RawLLMResponse with sensible defaults for non-tested fields."""
    return RawLLMResponse(
        doc_id=doc_id,
        content=content,
        finish_reason=finish_reason,
        input_tokens=100,
        output_tokens=50,
        model="gpt-4o",
    )


# --- Success cases ---


def test_parse_response_valid_json_object():
    """Valid JSON object with finish_reason 'stop' returns ParsedResult."""
    raw = _make_raw('{"doc_type": "regulation", "confidence": 0.92}')
    result = parse_response(raw)

    assert isinstance(result, ParsedResult)
    assert result.doc_id == "doc_abc123"
    assert result.data == {"doc_type": "regulation", "confidence": 0.92}


def test_parse_response_empty_object():
    """Empty JSON object is valid (schema validation is separate)."""
    raw = _make_raw("{}")
    result = parse_response(raw)

    assert result.data == {}


def test_parse_response_nested_json():
    """Nested JSON structures are preserved."""
    content = '{"classification": {"type": "regulation", "sub": [1, 2]}}'
    raw = _make_raw(content)
    result = parse_response(raw)

    assert result.data["classification"]["type"] == "regulation"
    assert result.data["classification"]["sub"] == [1, 2]


# --- Truncated response ---


def test_parse_response_truncated():
    """finish_reason 'length' raises ParseError with type 'truncated_response'."""
    raw = _make_raw('{"doc_type": "reg', finish_reason="length")

    with pytest.raises(ParseError) as exc_info:
        parse_response(raw)
    assert exc_info.value.error_type == "truncated_response"
    assert "truncated" in exc_info.value.message.lower()


def test_parse_response_truncated_checked_before_json_parsing():
    """Truncation is detected before attempting JSON parse (even if JSON is technically valid)."""
    raw = _make_raw('{"complete": true}', finish_reason="length")

    with pytest.raises(ParseError) as exc_info:
        parse_response(raw)
    assert exc_info.value.error_type == "truncated_response"


# --- Malformed response ---


def test_parse_response_malformed_json():
    """Invalid JSON raises ParseError with type 'malformed_response'."""
    raw = _make_raw("not valid json at all")

    with pytest.raises(ParseError) as exc_info:
        parse_response(raw)
    assert exc_info.value.error_type == "malformed_response"


def test_parse_response_json_array_rejected():
    """Valid JSON that isn't an object raises ParseError."""
    raw = _make_raw('["not", "an", "object"]')

    with pytest.raises(ParseError) as exc_info:
        parse_response(raw)
    assert exc_info.value.error_type == "malformed_response"


def test_parse_response_json_string_rejected():
    """A JSON string (not object) raises ParseError."""
    raw = _make_raw('"just a string"')

    with pytest.raises(ParseError) as exc_info:
        parse_response(raw)
    assert exc_info.value.error_type == "malformed_response"
```

- [x] **3.2: Run tests, verify they fail**

Run: `pytest tests/test_response_parser.py -v`

Expected: FAIL — `ModuleNotFoundError: No module named 'custom_analyser.response_parser'`

- [x] **3.3: Implement `custom_analyser/response_parser.py`**

```python
"""Response parsing — extracts structured data from raw LLM responses."""

import json
from dataclasses import dataclass


@dataclass
class RawLLMResponse:
    """Raw API response before parsing.

    See data.md Section 4.3 for the full contract.
    """

    doc_id: str
    content: str
    finish_reason: str
    input_tokens: int
    output_tokens: int
    model: str


@dataclass
class ParsedResult:
    """Successfully parsed LLM response.

    See data.md Section 4.4 for the full contract.
    """

    doc_id: str
    data: dict


class ParseError(Exception):
    """Error during response parsing.

    Attributes:
        error_type: One of 'truncated_response' or 'malformed_response'.
        message: Human-readable description of what went wrong.
    """

    def __init__(self, error_type: str, message: str):
        self.error_type = error_type
        self.message = message
        super().__init__(message)


def parse_response(raw: RawLLMResponse) -> ParsedResult:
    """Parse a raw LLM response into structured data.

    Checks finish_reason first (truncation detection), then parses JSON
    content. The response must be a JSON object (dict), not an array or
    primitive.

    Args:
        raw: The raw API response to parse.

    Returns:
        ParsedResult with the parsed dict.

    Raises:
        ParseError: With error_type 'truncated_response' if finish_reason
            is 'length', or 'malformed_response' if content isn't a valid
            JSON object.
    """
    if raw.finish_reason == "length":
        raise ParseError(
            "truncated_response",
            f"Response truncated (finish_reason='length') for doc {raw.doc_id}",
        )

    try:
        data = json.loads(raw.content)
    except json.JSONDecodeError as e:
        raise ParseError(
            "malformed_response",
            f"Invalid JSON in response for doc {raw.doc_id}: {e}",
        ) from e

    if not isinstance(data, dict):
        raise ParseError(
            "malformed_response",
            f"Response is not a JSON object for doc {raw.doc_id}: "
            f"got {type(data).__name__}",
        )

    return ParsedResult(doc_id=raw.doc_id, data=data)
```

- [x] **3.4: Run tests, verify they pass**

Run: `pytest tests/test_response_parser.py -v`

Expected: All 9 tests PASS.

- [x] **3.5: Commit**

```bash
git add custom_analyser/response_parser.py tests/test_response_parser.py
git commit -m "feat: response parser with truncation detection and JSON parsing"
```

  ✓ Done — 3.4 plan predicted 9 tests but test code defines 8 test functions (plan miscount). All 8 pass.

---

### Task 4: Schema Validator — JSON Schema Translation (TDD)

**Files:**
- Create: `tests/test_schema_validator.py`
- Create: `custom_analyser/schema_validator.py`

**Reference:**
- Output schema YAML syntax: `.context/data.md` Section 2.6
- Schema validator: `.context/architecture.md` Section 2.3

- [x] **4.1: Write failing tests for schema translation**

Create `tests/test_schema_validator.py`:
```python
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
```

- [x] **4.2: Run tests, verify they fail**

Run: `pytest tests/test_schema_validator.py -v`

Expected: FAIL — `ModuleNotFoundError: No module named 'custom_analyser.schema_validator'`

- [x] **4.3: Implement `custom_analyser/schema_validator.py` (translation only)**

```python
"""Schema validation for LLM responses.

Translates simplified YAML schema definitions to JSON Schema and validates
LLM responses against them using the jsonschema library.
"""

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
```

- [x] **4.4: Run tests, verify they pass**

Run: `pytest tests/test_schema_validator.py -v`

Expected: All 6 tests PASS.

- [x] **4.5: Commit**

```bash
git add custom_analyser/schema_validator.py tests/test_schema_validator.py
git commit -m "feat: schema validator YAML-to-JSON-Schema translation"
```

  ✓ Done as specified

---

### Task 5: Schema Validator — Response Validation (TDD)

**Files:**
- Modify: `tests/test_schema_validator.py`
- Modify: `custom_analyser/schema_validator.py`

- [x] **5.1: Write failing tests for response validation**

Add these imports at the top of `tests/test_schema_validator.py` (below existing imports):
```python
import pytest

from custom_analyser.schema_validator import SchemaValidationError, validate_response
```

Add these tests at the end of `tests/test_schema_validator.py`:
```python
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
```

- [x] **5.2: Run tests, verify new validation tests fail**

Run: `pytest tests/test_schema_validator.py -v`

Expected:
- 6 Task 4 tests — PASS
- `test_validate_response_valid` — **FAIL** (`ImportError: cannot import name 'SchemaValidationError'`)
- All other new tests — **FAIL** (same import error)

6 new tests should fail.

- [x] **5.3: Add validation to `custom_analyser/schema_validator.py`**

Add this import at the top (below existing imports):
```python
import jsonschema
```

Add the exception class and validation function at the end of the file (after `_field_to_schema`):

```python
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
```

- [x] **5.4: Run tests, verify all pass**

Run: `pytest tests/test_schema_validator.py -v`

Expected: All 12 tests PASS.

- [x] **5.5: Run full project test suite**

Run: `pytest -v`

Expected: All tests pass across all modules:
- `tests/test_config.py` — 35 tests
- `tests/test_prompt_builder.py` — 13 tests
- `tests/test_response_parser.py` — 9 tests
- `tests/test_schema_validator.py` — 12 tests

Total: 69 tests, all passing.

- [x] **5.6: Commit**

```bash
git add custom_analyser/schema_validator.py tests/test_schema_validator.py
git commit -m "feat: schema validator response validation via jsonschema"
```

  ✓ Done — 5.5 plan predicted 69 total tests, actual is 67 (plan miscounted 9 instead of 8 for tasks 1 and 3). All 67 pass: test_config 35, test_prompt_builder 12, test_response_parser 8, test_schema_validator 12.
