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
