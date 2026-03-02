"""Tests for config loading and validation."""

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
