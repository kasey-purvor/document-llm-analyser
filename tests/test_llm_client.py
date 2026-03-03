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
