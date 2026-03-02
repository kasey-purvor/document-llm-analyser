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
