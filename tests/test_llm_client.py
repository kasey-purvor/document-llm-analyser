"""Tests for LLM client — LLM API communication."""

import json

import httpx
import pytest

from custom_analyser.config import Config
from custom_analyser.llm_client import (
    FatalProviderError,
    LLMError,
    LLMResponse,
    OpenAICompatibleProvider,
    create_provider,
)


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

    @pytest.mark.parametrize("status_code", [401, 402, 403])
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

    def test_connect_timeout_raises_retriable_timeout(self):
        def handler(request):
            raise httpx.ConnectTimeout("connection timed out")

        provider = _make_provider(handler)
        with pytest.raises(LLMError) as exc_info:
            provider.send("test")
        assert exc_info.value.error_type == "timeout"
        assert exc_info.value.retriable is True

    def test_transport_error_raises_retriable_api_error(self):
        def handler(request):
            raise httpx.ConnectError("DNS resolution failed")

        provider = _make_provider(handler)
        with pytest.raises(LLMError) as exc_info:
            provider.send("test")
        assert exc_info.value.error_type == "api_error"
        assert exc_info.value.retriable is True

    def test_malformed_200_body_raises_retriable_api_error(self):
        provider = _make_provider(
            lambda r: httpx.Response(200, json={"unexpected": "format"})
        )
        with pytest.raises(LLMError) as exc_info:
            provider.send("test")
        assert exc_info.value.error_type == "api_error"
        assert exc_info.value.retriable is True

    def test_empty_choices_raises_retriable_api_error(self):
        provider = _make_provider(
            lambda r: httpx.Response(
                200,
                json={"choices": [], "usage": {"prompt_tokens": 0, "completion_tokens": 0}, "model": "x"},
            )
        )
        with pytest.raises(LLMError) as exc_info:
            provider.send("test")
        assert exc_info.value.error_type == "api_error"
        assert exc_info.value.retriable is True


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
