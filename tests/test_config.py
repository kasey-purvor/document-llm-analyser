"""Tests for config loading and validation."""

import pytest
from pydantic import ValidationError

from custom_analyser.config import load_config


def _minimal_config():
    """Minimal valid config - only required fields."""
    return {
        "analysis_key": "test_analysis",
        "database": {
            "connection_env_var": "MONGO_URI",
            "name": "test_db",
            "collection": "test_collection",
        },
        "fields": ["title", "content"],
        "prompt": "Analyse this: {document}",
        "llm": {
            "model_id": "openai/gpt-4o-mini",
        },
        "api": {
            "provider": "openrouter",
            "api_key_env_var": "API_KEY",
        },
    }


def test_load_full_config(write_config):
    """Loading a config with all fields specified preserves every value."""
    config_dict = {
        "analysis_key": "classification-v1",
        "database": {
            "connection_env_var": "MONGO_URI",
            "name": "legislation_db",
            "collection": "documents",
        },
        "selection": {
            "query": {"status": "active"},
            "limit": 100,
            "random_sample": True,
        },
        "fields": ["title", "metadata.jurisdiction", "content"],
        "field_format": "json",
        "prompt": "Classify this document:\n{document}\n{schema}",
        "output_schema": {
            "doc_type": {"type": "string", "enum": ["regulation", "statute"]},
            "confidence": {"type": "number"},
        },
        "llm": {
            "model_id": "anthropic/claude-sonnet-4",
            "temperature": 0.5,
            "max_tokens": 500,
            "reasoning_effort": "medium",
        },
        "api": {
            "provider": "openai",
            "api_key_env_var": "OPENAI_KEY",
            "base_url": "https://custom.api.com",
            "timeout_seconds": 60,
        },
        "processing": {
            "max_concurrent": 10,
            "max_retries": 5,
            "backoff_seconds": [2, 5, 10, 20, 40],
            "requests_per_minute": 100,
            "consecutive_failure_limit": 5,
            "error_rate_window": 50,
            "error_rate_threshold": 0.3,
        },
        "logging": {
            "console_level": "WARNING",
            "file_level": "INFO",
        },
        "pricing": {
            "input_per_million": 3.0,
            "output_per_million": 15.0,
        },
        "aggregations": [
            {
                "name": "type_by_jurisdiction",
                "type": "cross_tab",
                "row_field": "doc_type",
                "column_field": "jurisdiction",
            },
        ],
    }

    config = load_config(write_config(config_dict))

    # Top-level fields
    assert config.analysis_key == "classification-v1"
    assert config.fields == ["title", "metadata.jurisdiction", "content"]
    assert config.field_format == "json"
    assert "Classify this document" in config.prompt
    assert config.output_schema["doc_type"]["type"] == "string"

    # Database
    assert config.database.connection_env_var == "MONGO_URI"
    assert config.database.name == "legislation_db"
    assert config.database.collection == "documents"

    # Selection
    assert config.selection.query == {"status": "active"}
    assert config.selection.limit == 100
    assert config.selection.random_sample is True

    # LLM
    assert config.llm.model_id == "anthropic/claude-sonnet-4"
    assert config.llm.temperature == 0.5
    assert config.llm.max_tokens == 500
    assert config.llm.reasoning_effort == "medium"

    # API
    assert config.api.provider == "openai"
    assert config.api.api_key_env_var == "OPENAI_KEY"
    assert config.api.base_url == "https://custom.api.com"
    assert config.api.timeout_seconds == 60

    # Processing
    assert config.processing.max_concurrent == 10
    assert config.processing.max_retries == 5
    assert config.processing.backoff_seconds == [2.0, 5.0, 10.0, 20.0, 40.0]
    assert config.processing.requests_per_minute == 100
    assert config.processing.consecutive_failure_limit == 5
    assert config.processing.error_rate_window == 50
    assert config.processing.error_rate_threshold == 0.3

    # Logging
    assert config.logging.console_level == "WARNING"
    assert config.logging.file_level == "INFO"

    # Pricing
    assert config.pricing.input_per_million == 3.0
    assert config.pricing.output_per_million == 15.0

    # Aggregations
    assert len(config.aggregations) == 1
    assert config.aggregations[0]["name"] == "type_by_jurisdiction"


def test_load_minimal_config_defaults(write_config):
    """Loading config with only required fields populates all defaults."""
    config = load_config(write_config(_minimal_config()))

    # Required fields are set
    assert config.analysis_key == "test_analysis"
    assert config.database.name == "test_db"
    assert config.fields == ["title", "content"]
    assert config.prompt == "Analyse this: {document}"
    assert config.llm.model_id == "openai/gpt-4o-mini"
    assert config.api.provider == "openrouter"

    # Optional top-level fields
    assert config.field_format == "key_value"
    assert config.output_schema is None
    assert config.aggregations is None

    # Selection defaults
    assert config.selection.query == {}
    assert config.selection.limit == 0
    assert config.selection.random_sample is False

    # LLM defaults
    assert config.llm.temperature == 0.0
    assert config.llm.max_tokens is None
    assert config.llm.reasoning_effort is None

    # API defaults
    assert config.api.base_url is None
    assert config.api.timeout_seconds == 120

    # Processing defaults
    assert config.processing.max_concurrent == 20
    assert config.processing.max_retries == 3
    assert config.processing.backoff_seconds == [1.0, 3.0, 8.0]
    assert config.processing.requests_per_minute == 0
    assert config.processing.consecutive_failure_limit == 10
    assert config.processing.error_rate_window == 30
    assert config.processing.error_rate_threshold == 0.5

    # Logging defaults
    assert config.logging.console_level == "INFO"
    assert config.logging.file_level == "DEBUG"

    # Pricing defaults
    assert config.pricing.input_per_million == 0.0
    assert config.pricing.output_per_million == 0.0


def test_invalid_analysis_key_format(write_config):
    """analysis_key with uppercase or special chars is rejected."""
    config_dict = _minimal_config()
    config_dict["analysis_key"] = "Invalid Key!"
    with pytest.raises(ValidationError, match="analysis_key"):
        load_config(write_config(config_dict))


def test_invalid_field_format(write_config):
    """field_format must be 'key_value' or 'json'."""
    config_dict = _minimal_config()
    config_dict["field_format"] = "xml"
    with pytest.raises(ValidationError, match="field_format"):
        load_config(write_config(config_dict))


def test_invalid_api_provider(write_config):
    """api.provider must be 'openrouter' or 'openai'."""
    config_dict = _minimal_config()
    config_dict["api"]["provider"] = "anthropic"
    with pytest.raises(ValidationError, match="provider"):
        load_config(write_config(config_dict))


def test_invalid_reasoning_effort(write_config):
    """llm.reasoning_effort must be low, medium, or high."""
    config_dict = _minimal_config()
    config_dict["llm"]["reasoning_effort"] = "extreme"
    with pytest.raises(ValidationError, match="reasoning_effort"):
        load_config(write_config(config_dict))


def test_invalid_log_level(write_config):
    """Logging levels must be DEBUG, INFO, WARNING, or ERROR."""
    config_dict = _minimal_config()
    config_dict["logging"] = {"console_level": "TRACE"}
    with pytest.raises(ValidationError, match="console_level"):
        load_config(write_config(config_dict))


def test_missing_required_field(write_config):
    """Missing a required top-level field raises ValidationError."""
    config_dict = _minimal_config()
    del config_dict["prompt"]
    with pytest.raises(ValidationError, match="prompt"):
        load_config(write_config(config_dict))


def test_missing_required_nested_field(write_config):
    """Missing a required nested field raises ValidationError."""
    config_dict = _minimal_config()
    del config_dict["database"]["name"]
    with pytest.raises(ValidationError, match="name"):
        load_config(write_config(config_dict))


def test_error_rate_threshold_out_of_range(write_config):
    """error_rate_threshold must be between 0.0 and 1.0."""
    config_dict = _minimal_config()
    config_dict["processing"] = {"error_rate_threshold": 1.5}
    with pytest.raises(ValidationError, match="error_rate_threshold"):
        load_config(write_config(config_dict))


def test_unknown_config_key_rejected(write_config):
    """Unknown top-level config keys are rejected (catches typos)."""
    config_dict = _minimal_config()
    config_dict["anlaysis_key_typo"] = "oops"
    with pytest.raises(ValidationError):
        load_config(write_config(config_dict))


def test_empty_config_file(tmp_path):
    """Empty config file raises ValueError."""
    path = tmp_path / "empty.yaml"
    path.write_text("")
    with pytest.raises(ValueError, match="empty"):
        load_config(path)


def test_non_dict_config_file(tmp_path):
    """Config file with non-mapping content raises ValueError."""
    path = tmp_path / "bad.yaml"
    path.write_text("just a string")
    with pytest.raises(ValueError, match="YAML mapping"):
        load_config(path)
