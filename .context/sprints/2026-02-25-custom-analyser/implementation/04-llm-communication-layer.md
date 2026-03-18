# LLM Communication Layer Implementation Plan

> **For Claude:** REQUIRED SUB-SKILL: Use executing-plans to implement this plan task-by-task.

**Goal:** Build the LLM client module (provider protocol, OpenAI-compatible implementation, error classification) and rate limiter — everything that talks to the LLM API.

**Architecture:** `LLMProvider` protocol defines a single `send()` method. `OpenAICompatibleProvider` implements it for OpenAI and OpenRouter APIs via `httpx`. A `create_provider()` factory reads config and creates the right provider. `RateLimiter` is a separate token-bucket module for RPM throttling. All tests use `httpx.MockTransport` for canned HTTP responses — no real API calls.

**Tech Stack:** httpx (HTTP client + MockTransport for tests), pytest (testing)

**Key design note:** The provider's `send()` returns an `LLMResponse` dataclass (content, finish_reason, tokens, model) WITHOUT `doc_id`. The provider is document-agnostic. The worker (chunk 6) attaches `doc_id` to create the full `RawLLMResponse` from `response_parser.py`. Two separate dataclasses exist because the provider shouldn't know about documents.

---

### Task 1: LLM module data types

**Files:**
- Create: `tests/test_llm_client.py`
- Create: `custom_analyser/llm_client.py`

- [x] **1.1: Write failing tests**

Create `tests/test_llm_client.py`:

```python
"""Tests for LLM client — LLM API communication."""

import json

import httpx
import pytest

from custom_analyser.llm_client import (
    FatalProviderError,
    LLMError,
    LLMResponse,
)


class TestDataTypes:
    """LLMResponse, LLMError, FatalProviderError exist with expected attributes."""

    def test_llm_response_attributes(self):
        r = LLMResponse(
            content='{"result": "ok"}',
            finish_reason="stop",
            input_tokens=100,
            output_tokens=50,
            model="test-model",
        )
        assert r.content == '{"result": "ok"}'
        assert r.finish_reason == "stop"
        assert r.input_tokens == 100
        assert r.output_tokens == 50
        assert r.model == "test-model"

    def test_llm_error_attributes(self):
        e = LLMError("timeout", retriable=True, message="timed out")
        assert e.error_type == "timeout"
        assert e.retriable is True
        assert e.message == "timed out"
        assert isinstance(e, Exception)

    def test_fatal_provider_error_attributes(self):
        e = FatalProviderError("auth failed")
        assert e.message == "auth failed"
        assert isinstance(e, Exception)
```

- [x] **1.2: Run tests to verify they fail**

Run: `pytest tests/test_llm_client.py -v`

Expected: ImportError — `custom_analyser.llm_client` doesn't exist yet.

- [x] **1.3: Implement data types**

Create `custom_analyser/llm_client.py`:

```python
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
```

- [x] **1.4: Run tests to verify they pass**

Run: `pytest tests/test_llm_client.py -v`

Expected: 3 passed.

- [x] **1.5: Commit**
  ✓ Done as specified

```bash
git add custom_analyser/llm_client.py tests/test_llm_client.py
git commit -m "feat: add LLM module data types — LLMResponse, LLMError, FatalProviderError, LLMProvider protocol"
```

---

### Task 2: OpenAICompatibleProvider — send() happy path

**Files:**
- Modify: `tests/test_llm_client.py`
- Modify: `custom_analyser/llm_client.py`

- [x] **2.1: Write failing tests**

Add these module-level helpers and test class to `tests/test_llm_client.py`. Also add `OpenAICompatibleProvider` to the existing import block.

Helper functions (add after imports, before TestDataTypes):

```python
def _make_success_response(
    content='{"result": "ok"}',
    model="test-model",
    prompt_tokens=100,
    completion_tokens=50,
):
    """Build an OpenAI-format success HTTP response."""
    return httpx.Response(
        200,
        json={
            "choices": [
                {
                    "message": {"content": content},
                    "finish_reason": "stop",
                }
            ],
            "usage": {
                "prompt_tokens": prompt_tokens,
                "completion_tokens": completion_tokens,
            },
            "model": model,
        },
    )


def _make_provider(handler, **overrides):
    """Create an OpenAICompatibleProvider with a mock HTTP transport.

    Default settings: non-reasoning openai provider, no max_tokens.
    Override any constructor arg via keyword arguments.
    """
    defaults = {
        "api_key": "test-key",
        "base_url": "https://api.test.com/v1",
        "timeout_seconds": 30,
        "model_id": "test-model",
        "temperature": 0.0,
        "max_tokens": None,
        "reasoning_effort": None,
        "provider": "openai",
    }
    defaults.update(overrides)
    client = httpx.Client(transport=httpx.MockTransport(handler))
    return OpenAICompatibleProvider(**defaults, http_client=client)
```

Test class (add after TestDataTypes):

```python
class TestSendHappyPath:
    """Successful request/response cycle through send()."""

    def test_successful_response_returns_llm_response(self):
        provider = _make_provider(lambda r: _make_success_response())
        result = provider.send("test prompt")

        assert isinstance(result, LLMResponse)
        assert result.content == '{"result": "ok"}'
        assert result.finish_reason == "stop"
        assert result.input_tokens == 100
        assert result.output_tokens == 50
        assert result.model == "test-model"

    def test_request_sent_correctly(self):
        captured = []

        def handler(request):
            captured.append(request)
            return _make_success_response()

        provider = _make_provider(handler)
        provider.send("analyse this document")

        req = captured[0]
        assert req.url.path == "/v1/chat/completions"
        assert req.headers["authorization"] == "Bearer test-key"
        body = json.loads(req.content)
        assert body["model"] == "test-model"
        assert body["messages"] == [{"role": "user", "content": "analyse this document"}]
        assert body["response_format"] == {"type": "json_object"}

    def test_close_does_not_raise(self):
        provider = _make_provider(lambda r: _make_success_response())
        provider.close()  # Should not raise
```

- [x] **2.2: Run tests to verify they fail**

Run: `pytest tests/test_llm_client.py::TestSendHappyPath -v`

Expected: ImportError — `OpenAICompatibleProvider` doesn't exist yet.

- [x] **2.3: Implement OpenAICompatibleProvider**

Add to `custom_analyser/llm_client.py` after the `LLMProvider` class:

```python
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
                timeout=httpx.Timeout(connect=5.0, read=float(timeout_seconds))
            )

    def send(self, prompt: str) -> LLMResponse:
        """Send a prompt to the LLM and return the response.

        Raises:
            LLMError: On retriable per-document failures.
            FatalProviderError: On immediately fatal conditions (401/403).
        """
        body = self._build_request_body(prompt)
        response = self._client.post(
            f"{self._base_url}/chat/completions",
            json=body,
            headers={"Authorization": f"Bearer {self._api_key}"},
        )
        if response.status_code == 200:
            return self._parse_http_response(response)
        raise self._classify_error(response)

    def close(self) -> None:
        """Close the underlying HTTP client."""
        self._client.close()

    def _build_request_body(self, prompt: str) -> dict:
        """Build request payload. Minimal version — parameter mapping in Task 3."""
        return {
            "model": self._model_id,
            "messages": [{"role": "user", "content": prompt}],
            "response_format": {"type": "json_object"},
        }

    def _parse_http_response(self, response: httpx.Response) -> LLMResponse:
        """Extract LLM fields from a successful OpenAI-format JSON response."""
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

    def _classify_error(self, response: httpx.Response) -> LLMError | FatalProviderError:
        """Stub — proper error classification added in Task 4."""
        return LLMError(
            "stub_error", retriable=False, message="Not yet implemented"
        )
```

**Note:** `_build_request_body` only includes the base fields (model, messages, response_format). Temperature, max_tokens, and reasoning parameters are added in Task 3. `_classify_error` is a stub — replaced in Task 4. `send()` does not handle timeouts yet — added in Task 4.

- [x] **2.4: Run tests to verify they pass**

Run: `pytest tests/test_llm_client.py -v`

Expected: 6 passed (3 data types + 3 happy path).

- [x] **2.5: Commit**
  ✓ Done as specified

```bash
git add tests/test_llm_client.py custom_analyser/llm_client.py
git commit -m "feat: add OpenAICompatibleProvider with send() happy path"
```

---

### Task 3: Request body — provider-specific parameter mapping

**Files:**
- Modify: `tests/test_llm_client.py`
- Modify: `custom_analyser/llm_client.py`

This tests the parameter mapping table from `architecture.md` Section 2.1:
- Non-reasoning: temperature included, max_tokens as `max_tokens`
- Reasoning + OpenAI: temperature omitted, `max_completion_tokens`, `reasoning_effort`
- Reasoning + OpenRouter: temperature omitted, `max_tokens` (OpenRouter maps internally), `reasoning: {effort: ...}`

- [x] **3.1: Write failing tests**

Add to `tests/test_llm_client.py` after TestSendHappyPath:

```python
class TestRequestBody:
    """Provider-specific parameter mapping in the request body.

    See architecture.md Section 2.1 parameter mapping table.
    """

    def _capture_body(self, **provider_overrides):
        """Send a request and return the captured JSON body."""
        captured = []

        def handler(request):
            captured.append(json.loads(request.content))
            return _make_success_response()

        provider = _make_provider(handler, **provider_overrides)
        provider.send("test")
        return captured[0]

    def test_non_reasoning_includes_temperature_and_max_tokens(self):
        body = self._capture_body(temperature=0.7, max_tokens=1000)
        assert body["temperature"] == 0.7
        assert body["max_tokens"] == 1000
        assert "reasoning_effort" not in body
        assert "reasoning" not in body
        assert "max_completion_tokens" not in body

    def test_reasoning_openai_parameters(self):
        body = self._capture_body(
            reasoning_effort="medium", max_tokens=4096, provider="openai"
        )
        assert "temperature" not in body
        assert body["max_completion_tokens"] == 4096
        assert body["reasoning_effort"] == "medium"
        assert "max_tokens" not in body
        assert "reasoning" not in body

    def test_reasoning_openrouter_parameters(self):
        body = self._capture_body(
            reasoning_effort="high", max_tokens=4096, provider="openrouter"
        )
        assert "temperature" not in body
        assert body["max_tokens"] == 4096
        assert body["reasoning"] == {"effort": "high"}
        assert "max_completion_tokens" not in body
        assert "reasoning_effort" not in body

    def test_max_tokens_none_omitted_from_body(self):
        body = self._capture_body(max_tokens=None)
        assert "max_tokens" not in body
        assert "max_completion_tokens" not in body
```

- [x] **3.2: Run tests to verify they fail**

Run: `pytest tests/test_llm_client.py::TestRequestBody -v`

Expected: `test_non_reasoning_includes_temperature_and_max_tokens` FAILS (KeyError — temperature not in body). `test_reasoning_openai_parameters` FAILS (no max_completion_tokens). `test_reasoning_openrouter_parameters` FAILS (no reasoning key). `test_max_tokens_none_omitted_from_body` PASSES (coincidentally — current stub doesn't add max_tokens anyway).

- [x] **3.3: Implement full parameter mapping**

Replace `_build_request_body` in `custom_analyser/llm_client.py`:

```python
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
```

- [x] **3.4: Run tests to verify they pass**

Run: `pytest tests/test_llm_client.py -v`

Expected: 10 passed (3 data types + 3 happy path + 4 request body).

- [x] **3.5: Commit**
  ✓ Done as specified

```bash
git add tests/test_llm_client.py custom_analyser/llm_client.py
git commit -m "feat: add provider-specific parameter mapping for reasoning models"
```

---

### Task 4: Error classification

**Files:**
- Modify: `tests/test_llm_client.py`
- Modify: `custom_analyser/llm_client.py`

Tests all error paths from `architecture.md` Section 2.1 error classification table. Timeout is handled in `send()` via try/except; HTTP errors are handled by `_classify_error`.

- [x] **4.1: Write failing tests**

Add to `tests/test_llm_client.py` after TestRequestBody:

```python
class TestErrorClassification:
    """Error mapping from HTTP signals to LLMError/FatalProviderError.

    See architecture.md Section 2.1 error classification table.
    """

    def test_timeout_raises_retriable_error(self):
        def handler(request):
            raise httpx.ReadTimeout("timed out")

        provider = _make_provider(handler)
        with pytest.raises(LLMError) as exc_info:
            provider.send("test")
        assert exc_info.value.error_type == "timeout"
        assert exc_info.value.retriable is True

    @pytest.mark.parametrize("status_code", [500, 502, 503])
    def test_server_error_raises_retriable_api_error(self, status_code):
        provider = _make_provider(
            lambda r: httpx.Response(status_code, text="server error")
        )
        with pytest.raises(LLMError) as exc_info:
            provider.send("test")
        assert exc_info.value.error_type == "api_error"
        assert exc_info.value.retriable is True

    def test_rate_limit_raises_retriable_error(self):
        provider = _make_provider(
            lambda r: httpx.Response(429, text="rate limited")
        )
        with pytest.raises(LLMError) as exc_info:
            provider.send("test")
        assert exc_info.value.error_type == "rate_limit"
        assert exc_info.value.retriable is True

    @pytest.mark.parametrize("status_code", [401, 403])
    def test_auth_error_raises_fatal_provider_error(self, status_code):
        provider = _make_provider(
            lambda r: httpx.Response(status_code, text="unauthorized")
        )
        with pytest.raises(FatalProviderError):
            provider.send("test")

    @pytest.mark.parametrize("error_body", [
        '{"error": {"message": "maximum context length exceeded"}}',
        '{"error": {"code": "context_length_exceeded"}}',
    ])
    def test_context_length_raises_non_retriable_error(self, error_body):
        provider = _make_provider(
            lambda r: httpx.Response(400, text=error_body)
        )
        with pytest.raises(LLMError) as exc_info:
            provider.send("test")
        assert exc_info.value.error_type == "context_length_exceeded"
        assert exc_info.value.retriable is False

    def test_other_client_error_raises_retriable_api_error(self):
        provider = _make_provider(
            lambda r: httpx.Response(400, text='{"error": "bad request"}')
        )
        with pytest.raises(LLMError) as exc_info:
            provider.send("test")
        assert exc_info.value.error_type == "api_error"
        assert exc_info.value.retriable is True
```

- [x] **4.2: Run tests to verify they fail**

Run: `pytest tests/test_llm_client.py::TestErrorClassification -v`

Expected: ALL fail. Timeout test gets an unhandled `httpx.ReadTimeout` (no try/except yet). Other tests get wrong error type from the stub `_classify_error`.

- [x] **4.3: Implement error classification**

Two changes in `custom_analyser/llm_client.py`:

**1. Add timeout handling to `send()`** — wrap the POST call in try/except:

Replace the current `send()` method body with:

```python
    def send(self, prompt: str) -> LLMResponse:
        """Send a prompt to the LLM and return the response.

        Raises:
            LLMError: On retriable per-document failures.
            FatalProviderError: On immediately fatal conditions (401/403).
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

        if response.status_code == 200:
            return self._parse_http_response(response)

        raise self._classify_error(response)
```

**2. Replace `_classify_error` stub** with proper implementation:

```python
    def _classify_error(self, response: httpx.Response) -> LLMError | FatalProviderError:
        """Map HTTP status codes and body content to error types.

        See architecture.md Section 2.1 error classification table.
        """
        status = response.status_code

        if status in (401, 403):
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
```

- [x] **4.4: Run tests to verify they pass**

Run: `pytest tests/test_llm_client.py -v`

Expected: All passed. Count depends on parametrize expansion — should be ~20 (3 + 3 + 4 + 10).

- [x] **4.5: Commit**
  ✓ Done as specified

```bash
git add tests/test_llm_client.py custom_analyser/llm_client.py
git commit -m "feat: add error classification — timeout, rate limit, auth, context length"
```

---

### Task 5: create_provider() factory

**Files:**
- Modify: `tests/test_llm_client.py`
- Modify: `custom_analyser/llm_client.py`

Factory function that reads config, resolves the API key from the environment, applies provider default base URLs, and creates an `OpenAICompatibleProvider`.

- [x] **5.1: Write failing tests**

Add `create_provider` to the imports from `custom_analyser.llm_client` at the top of `tests/test_llm_client.py`. Also add `from custom_analyser.config import Config`.

Add after TestErrorClassification:

```python
class TestCreateProvider:
    """Factory creates provider with correct settings from config."""

    def _make_config(self, **api_overrides):
        """Build a minimal Config with optional API setting overrides."""
        config_dict = {
            "analysis_key": "test",
            "database": {
                "connection_env_var": "MONGO_URI",
                "name": "testdb",
                "collection": "docs",
            },
            "fields": ["title"],
            "prompt": "test prompt",
            "llm": {"model_id": "test-model"},
            "api": {
                "provider": "openai",
                "api_key_env_var": "TEST_KEY",
                **api_overrides,
            },
        }
        return Config.model_validate(config_dict)

    def test_openrouter_default_base_url(self, monkeypatch):
        monkeypatch.setenv("TEST_KEY", "sk-test")
        provider = create_provider(self._make_config(provider="openrouter"))
        assert isinstance(provider, OpenAICompatibleProvider)
        assert provider._base_url == "https://openrouter.ai/api/v1"

    def test_openai_default_base_url(self, monkeypatch):
        monkeypatch.setenv("TEST_KEY", "sk-test")
        provider = create_provider(self._make_config(provider="openai"))
        assert provider._base_url == "https://api.openai.com/v1"

    def test_custom_base_url_overrides_default(self, monkeypatch):
        monkeypatch.setenv("TEST_KEY", "sk-test")
        provider = create_provider(
            self._make_config(base_url="https://custom.api.com/v1")
        )
        assert provider._base_url == "https://custom.api.com/v1"

    def test_missing_env_var_raises_key_error(self, monkeypatch):
        monkeypatch.delenv("MISSING_KEY", raising=False)
        config = self._make_config(api_key_env_var="MISSING_KEY")
        with pytest.raises(KeyError):
            create_provider(config)
```

- [x] **5.2: Run tests to verify they fail**

Run: `pytest tests/test_llm_client.py::TestCreateProvider -v`

Expected: ImportError — `create_provider` doesn't exist yet.

- [x] **5.3: Implement create_provider**

Add `import os` to the imports at the top of `custom_analyser/llm_client.py` (add to existing import block).

Add after `OpenAICompatibleProvider` class:

```python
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
```

- [x] **5.4: Run tests to verify they pass**

Run: `pytest tests/test_llm_client.py -v`

Expected: All passed (previous + 4 new create_provider tests).

- [x] **5.5: Commit**
  ⚠️ Deviation — 5.3: `httpx.Timeout(connect=5.0, read=...)` requires all four params in installed httpx version. Added `write=5.0, pool=5.0` to satisfy API. Same outcome, no behavioral change.

```bash
git add tests/test_llm_client.py custom_analyser/llm_client.py
git commit -m "feat: add create_provider factory with provider default URLs"
```

---

### Task 6: RateLimiter

**Files:**
- Create: `tests/test_rate_limiter.py`
- Create: `custom_analyser/rate_limiter.py`

Token bucket RPM throttling. Thread-safe via `threading.Lock`. RPM of 0 disables limiting. Lazy refill — no background thread.

- [x] **6.1: Write failing tests**

Create `tests/test_rate_limiter.py`:

```python
"""Tests for RateLimiter — token bucket RPM throttling."""

import threading
import time

from custom_analyser.rate_limiter import RateLimiter


class TestRateLimiter:

    def test_disabled_when_rpm_zero(self):
        """RPM=0 means no limiting — acquire returns immediately."""
        limiter = RateLimiter(0)
        start = time.monotonic()
        for _ in range(100):
            limiter.acquire()
        elapsed = time.monotonic() - start
        assert elapsed < 0.1

    def test_burst_consumes_available_tokens(self):
        """Can make RPM requests immediately — bucket starts full."""
        limiter = RateLimiter(100)
        start = time.monotonic()
        for _ in range(100):
            limiter.acquire()
        elapsed = time.monotonic() - start
        assert elapsed < 0.5

    def test_blocks_after_burst_exhausted(self):
        """After exhausting burst capacity, acquire blocks until refill."""
        limiter = RateLimiter(600)  # 10 per second
        # Drain the bucket (600 iterations is fast — ~5ms)
        for _ in range(600):
            limiter.acquire()
        # Next call must wait for refill (~0.1s for 1 token at 10/sec)
        start = time.monotonic()
        limiter.acquire()
        elapsed = time.monotonic() - start
        assert elapsed > 0.05

    def test_concurrent_access_is_safe(self):
        """Multiple threads can call acquire without errors."""
        limiter = RateLimiter(10000)
        errors = []

        def worker():
            try:
                for _ in range(100):
                    limiter.acquire()
            except Exception as e:
                errors.append(e)

        threads = [threading.Thread(target=worker) for _ in range(10)]
        for t in threads:
            t.start()
        for t in threads:
            t.join(timeout=10)
        assert not errors
```

- [x] **6.2: Run tests to verify they fail**

Run: `pytest tests/test_rate_limiter.py -v`

Expected: ImportError — `custom_analyser.rate_limiter` doesn't exist yet.

- [x] **6.3: Implement RateLimiter**

Create `custom_analyser/rate_limiter.py`:

```python
"""Token bucket rate limiter for RPM throttling."""

import threading
import time


class RateLimiter:
    """Thread-safe token bucket rate limiter.

    RPM of 0 disables limiting. Uses lazy refill — tokens are recalculated
    from elapsed time on each acquire() call, no background thread.

    See architecture.md Section 2.2.
    """

    def __init__(self, requests_per_minute: int):
        self._rpm = requests_per_minute
        self._lock = threading.Lock()
        self._tokens = float(requests_per_minute)
        self._last_refill = time.monotonic()

    def acquire(self) -> None:
        """Block until a token is available, then consume one.

        When RPM is 0, returns immediately (no-op).
        """
        if self._rpm == 0:
            return

        while True:
            with self._lock:
                now = time.monotonic()
                elapsed = now - self._last_refill
                self._tokens = min(
                    float(self._rpm),
                    self._tokens + elapsed * (self._rpm / 60.0),
                )
                self._last_refill = now

                if self._tokens >= 1.0:
                    self._tokens -= 1.0
                    return

            time.sleep(0.01)
```

- [x] **6.4: Run tests to verify they pass**

Run: `pytest tests/test_rate_limiter.py -v`

Expected: 4 passed.

- [x] **6.5: Commit**
  ✓ Done as specified

```bash
git add custom_analyser/rate_limiter.py tests/test_rate_limiter.py
git commit -m "feat: add RateLimiter with token bucket RPM throttling"
```

---

### Task 7: Full test suite verification

**Files:** None (verification only)

- [x] **7.1: Run full test suite**

Run: `pytest -v`

Expected: All tests pass — 118 existing + ~24 new LLM client + 4 rate limiter = ~146 total. The exact count depends on parametrize expansion (6 error tests expand to 10 cases).

- [x] **7.2: Commit if any uncommitted changes remain**
  ✓ Done — all clean, no action needed

If all clean, no action needed. Otherwise:

```bash
git add -A
git commit -m "chore: chunk 4 complete — LLM communication layer"
```
