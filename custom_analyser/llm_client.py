"""LLM API communication — provider protocol, OpenAI-compatible implementation."""

import os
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
    """Immediately fatal condition (HTTP 401/402/403). Not caught by worker.

    Attributes:
        message: Human-readable description.
    """

    def __init__(self, message: str):
        self.message = message
        super().__init__(message)


class LLMProvider(Protocol):
    """Contract for LLM provider implementations. See architecture.md 2.1."""

    def send(self, prompt: str) -> LLMResponse: ...


class OpenAICompatibleProvider:
    """OpenAI-compatible LLM provider. Covers OpenAI and OpenRouter APIs.

    See architecture.md Section 2.1 for provider-specific parameter mapping.
    Accepts an optional http_client for test injection via MockTransport.
    """

    def __init__(
        self,
        *,
        api_key: str,
        base_url: str,
        timeout_seconds: int,
        model_id: str,
        temperature: float,
        max_tokens: int | None,
        reasoning_effort: str | None,
        provider: str,
        http_client: httpx.Client | None = None,
    ):
        self._api_key = api_key
        self._base_url = base_url
        self._model_id = model_id
        self._temperature = temperature
        self._max_tokens = max_tokens
        self._reasoning_effort = reasoning_effort
        self._provider = provider
        if http_client is not None:
            self._client = http_client
        else:
            self._client = httpx.Client(
                timeout=httpx.Timeout(
                    connect=5.0,
                    read=float(timeout_seconds),
                    write=5.0,
                    pool=5.0,
                )
            )

    def send(self, prompt: str) -> LLMResponse:
        """Send a prompt to the LLM and return the response.

        Raises:
            LLMError: On retriable per-document failures.
            FatalProviderError: On immediately fatal conditions (401/402/403).
        """
        body = self._build_request_body(prompt)
        try:
            response = self._client.post(
                f"{self._base_url}/chat/completions",
                json=body,
                headers={"Authorization": f"Bearer {self._api_key}"},
            )
        except httpx.TimeoutException:
            raise LLMError(
                "timeout", retriable=True, message="Request timed out"
            )
        except httpx.TransportError as e:
            raise LLMError(
                "api_error",
                retriable=True,
                message=f"Transport error: {e}",
            )

        if response.status_code == 200:
            return self._parse_http_response(response)

        raise self._classify_error(response)

    def close(self) -> None:
        """Close the underlying HTTP client."""
        self._client.close()

    def _build_request_body(self, prompt: str) -> dict:
        """Build the provider-specific request payload.

        Always: model, messages, response_format (json_object).
        Non-reasoning: temperature, max_tokens.
        Reasoning + OpenAI: max_completion_tokens, reasoning_effort.
        Reasoning + OpenRouter: max_tokens, reasoning.effort.
        """
        body: dict = {
            "model": self._model_id,
            "messages": [{"role": "user", "content": prompt}],
            "response_format": {"type": "json_object"},
        }
        is_reasoning = self._reasoning_effort is not None

        if not is_reasoning:
            body["temperature"] = self._temperature

        if self._max_tokens is not None:
            if is_reasoning and self._provider == "openai":
                body["max_completion_tokens"] = self._max_tokens
            else:
                body["max_tokens"] = self._max_tokens

        if is_reasoning:
            if self._provider == "openai":
                body["reasoning_effort"] = self._reasoning_effort
            elif self._provider == "openrouter":
                body["reasoning"] = {"effort": self._reasoning_effort}

        return body

    def _parse_http_response(self, response: httpx.Response) -> LLMResponse:
        """Extract LLM fields from a successful OpenAI-format JSON response.

        Raises LLMError if the 200 body doesn't match expected structure
        (missing keys, empty choices, etc.).
        """
        try:
            data = response.json()
            choice = data["choices"][0]
            usage = data["usage"]
            return LLMResponse(
                content=choice["message"]["content"],
                finish_reason=choice["finish_reason"],
                input_tokens=usage["prompt_tokens"],
                output_tokens=usage["completion_tokens"],
                model=data["model"],
            )
        except (KeyError, IndexError, TypeError) as e:
            raise LLMError(
                "api_error",
                retriable=True,
                message=f"Malformed response body: {e}",
            ) from e

    def _classify_error(self, response: httpx.Response) -> LLMError | FatalProviderError:
        """Map HTTP status codes and body content to error types.

        See architecture.md Section 2.1 error classification table.
        """
        status = response.status_code

        if status in (401, 402, 403):
            return FatalProviderError(
                f"Authentication failed (HTTP {status})"
            )

        if status == 429:
            return LLMError(
                "rate_limit",
                retriable=True,
                message=f"Rate limited (HTTP 429)",
            )

        if status in (500, 502, 503):
            return LLMError(
                "api_error",
                retriable=True,
                message=f"Server error (HTTP {status})",
            )

        # 400-level: check for context length indicators
        body_text = response.text
        body_lower = body_text.lower()
        if (
            "maximum context length" in body_lower
            or "context_length_exceeded" in body_lower
        ):
            return LLMError(
                "context_length_exceeded",
                retriable=False,
                message=f"Context length exceeded: {body_text[:200]}",
            )

        return LLMError(
            "api_error",
            retriable=True,
            message=f"API error (HTTP {status}): {body_text[:200]}",
        )


# Provider default base URLs (applied when config.api.base_url is null)
_PROVIDER_BASE_URLS = {
    "openrouter": "https://openrouter.ai/api/v1",
    "openai": "https://api.openai.com/v1",
}


def create_provider(config) -> LLMProvider:
    """Create an LLM provider from config.

    Resolves the API key from the environment variable, applies
    provider-specific default base URLs, and returns a configured
    OpenAICompatibleProvider.

    Args:
        config: A validated Config object.

    Raises:
        KeyError: If the API key environment variable is not set.
    """
    api_key = os.environ[config.api.api_key_env_var]

    base_url = config.api.base_url
    if base_url is None:
        base_url = _PROVIDER_BASE_URLS.get(config.api.provider, "")

    return OpenAICompatibleProvider(
        api_key=api_key,
        base_url=base_url,
        timeout_seconds=config.api.timeout_seconds,
        model_id=config.llm.model_id,
        temperature=config.llm.temperature,
        max_tokens=config.llm.max_tokens,
        reasoning_effort=config.llm.reasoning_effort,
        provider=config.api.provider,
    )
