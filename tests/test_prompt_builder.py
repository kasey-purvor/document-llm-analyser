"""Tests for prompt builder."""

import json

import pytest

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
