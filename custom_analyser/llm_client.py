"""LLM API communication — provider protocol, OpenAI-compatible implementation."""

from dataclasses import dataclass
from typing import Protocol

import httpx


@dataclass
class LLMResponse:
    """LLM-specific response fields returned by send().

    Does NOT include doc_id — the provider is document-agnostic.
    The worker attaches doc_id to form the full RawLLMResponse (data.md 4.3).
    """

    content: str
    finish_reason: str
    input_tokens: int
    output_tokens: int
    model: str


class LLMError(Exception):
    """Per-document LLM failure. Caught by the worker for retry/record decisions.

    Attributes:
        error_type: One of 'timeout', 'rate_limit', 'api_error',
            'context_length_exceeded'.
        retriable: Whether this error type can be retried.
        message: Human-readable description.
    """

    def __init__(self, error_type: str, *, retriable: bool, message: str):
        self.error_type = error_type
        self.retriable = retriable
        self.message = message
        super().__init__(message)


class FatalProviderError(Exception):
    """Immediately fatal condition (HTTP 401/403). Not caught by worker.

    Attributes:
        message: Human-readable description.
    """

    def __init__(self, message: str):
        self.message = message
        super().__init__(message)


class LLMProvider(Protocol):
    """Contract for LLM provider implementations. See architecture.md 2.1."""

    def send(self, prompt: str) -> LLMResponse: ...
